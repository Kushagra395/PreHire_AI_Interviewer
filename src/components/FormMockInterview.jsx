import React, { useEffect, useRef, useState } from "react";
import BreadCrumsCustom from "../components/BreadCrumsCustom";
import { zodResolver } from "@hookform/resolvers/zod";
import { FormProvider, useForm } from "react-hook-form";
import { z } from "zod";
import { useNavigate } from "react-router-dom";
import { useAuth } from "@clerk/clerk-react";
import { FileText, Loader, Trash2Icon, Upload, X } from "lucide-react";
import { toast } from "sonner";
import { db } from "@/config/firebaseConfig";
import { prehireApi } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import {
  addDoc,
  collection,
  deleteDoc,
  doc,
  getDocs,
  query,
  serverTimestamp,
  updateDoc,
  where,
  writeBatch,
} from "firebase/firestore";
import HeaderInterview from "./HeaderInterview";
import { Separator } from "@/components/ui/separator";
import { Button } from "./button";
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "./ui/form";
import { Input } from "./ui/input";
import { Textarea } from "./ui/textarea";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "./ui/select";
import LoaderPage from "@/Pages/LoaderPage";
import SaveModal from "./SaveModal";

const formSchema = z.object({
  position: z
    .string()
    .min(2, "Position must be at least 2 characters")
    .max(120, "Position must be 120 characters or less"),
  description: z.string().min(5, "Description is required"),
  experience: z.coerce
    .number()
    .min(0, "Experience cannot be negative")
    .max(50, "Experience must be 50 years or less"),
  techStack: z.string().min(1, "Tech stack is required"),
  interviewType: z.enum(["technical", "mixed", "behavioral"]).default("technical"),
  maxQuestions: z.coerce.number().int().min(2).max(10).default(5),
});

const defaultValuesFor = (interview) => ({
  position: interview?.position || "",
  description: interview?.description || "",
  experience: interview?.experience ?? 0,
  techStack: interview?.techStack || "",
  interviewType: interview?.interviewType || "technical",
  maxQuestions: interview?.maxQuestions || 5,
});

const FormMockInterview = ({ interview }) => {
  const form = useForm({
    resolver: zodResolver(formSchema),
    mode: "onChange",
    defaultValues: defaultValuesFor(interview),
  });

  const { isValid } = form.formState;
  const [loading, setLoading] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [uploadingResume, setUploadingResume] = useState(false);
  const [resumeError, setResumeError] = useState("");
  const [resumeMeta, setResumeMeta] = useState(() =>
    interview?.resumeId
      ? {
          resumeId: interview.resumeId,
          resumeFilename: interview.resumeFilename || "resume.pdf",
          ...(interview.resumeSummaryMeta || {}),
        }
      : null
  );
  const fileInputRef = useRef(null);
  const navigate = useNavigate();
  const { userId, getToken } = useAuth();

  const MAX_RESUME_BYTES = 5 * 1024 * 1024;

  const handleResumeSelected = async (event) => {
    const file = event.target.files?.[0];
    if (fileInputRef.current) fileInputRef.current.value = "";
    if (!file) return;

    setResumeError("");
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      const msg = "Only PDF (.pdf) files are accepted.";
      setResumeError(msg);
      toast.error(msg);
      return;
    }
    if (file.size === 0) {
      const msg = "The selected file is empty.";
      setResumeError(msg);
      toast.error(msg);
      return;
    }
    if (file.size > MAX_RESUME_BYTES) {
      const msg = "Resume PDF must be 5 MB or smaller.";
      setResumeError(msg);
      toast.error(msg);
      return;
    }

    setUploadingResume(true);
    try {
      const token = await getToken();
      if (!token) {
        throw new Error("Could not retrieve Clerk session token. Please sign in again.");
      }

      // If replacing a previously uploaded resume, best-effort delete old ephemeral record
      if (resumeMeta?.resumeId) {
        prehireApi.deleteResume(resumeMeta.resumeId, token).catch(() => {});
      }

      const result = await prehireApi.uploadResume(file, token);
      const profile = result.profile || {};
      const allSkills = [
        ...(profile.programming_languages || []),
        ...(profile.frameworks_and_tools || []),
        ...(profile.technical_skills || []),
      ];
      const uniqueSkills = Array.from(new Set(allSkills));
      const projectNames = (profile.projects || []).map((p) => p.name).filter(Boolean);

      // Keep ONLY lightweight metadata in React state / Firestore — never raw resume text or localStorage
      setResumeMeta({
        resumeId: result.resume_id,
        resumeFilename: profile.filename || file.name,
        skillCount: uniqueSkills.length,
        projectCount: projectNames.length,
        experienceCount: (profile.experience || []).length,
        topSkills: uniqueSkills.slice(0, 8),
        projectNames: projectNames.slice(0, 4),
        warnings: profile.extraction_warnings || [],
      });
      toast.success("Resume analyzed!", {
        description: `Found ${uniqueSkills.length} skills and ${projectNames.length} projects for personalized questions.`,
      });
    } catch (err) {
      const msg = err?.message || "Failed to process resume PDF.";
      setResumeError(msg);
      toast.error("Resume upload failed", { description: msg });
    } finally {
      setUploadingResume(false);
    }
  };

  const handleRemoveResume = async () => {
    const idToDelete = resumeMeta?.resumeId;
    setResumeMeta(null);
    setResumeError("");
    if (idToDelete) {
      try {
        const token = await getToken();
        if (token) {
          await prehireApi.deleteResume(idToDelete, token);
        }
      } catch {
        // Non-fatal if already expired
      }
    }
    toast.info("Resume removed from this interview.");
  };

  const title = interview ? interview.position : "Create a new mock interview";
  const breadCrumpPage = interview ? interview?.position : "Create";
  const actions = interview ? "Save Changes" : "Create Interview";

  const getToastMessage = interview
    ? { title: "Updated!", description: "Changes saved successfully." }
    : {
        title: "Created!",
        description: "Your adaptive AI mock interview is ready to start.",
      };

  const handleDelete = async () => {
    if (!interview?.id) return;
    setLoading(true);
    try {
      if (userId) {
        const answersQuery = query(
          collection(db, "userAnswers"),
          where("userId", "==", userId),
          where("mockIdRef", "==", interview.id)
        );
        const snap = await getDocs(answersQuery);
        if (!snap.empty) {
          const batch = writeBatch(db);
          snap.docs.forEach((d) => batch.delete(d.ref));
          await batch.commit();
        }
      }
      if (interview?.id) {
        const token = await getToken();
        if (interview.resumeId && token) {
          await prehireApi.deleteResume(interview.resumeId, token).catch(() => {});
        }
      }
      await deleteDoc(doc(db, "mockinterviews", interview.id));
      toast.success("Interview deleted successfully!");
      setDeleteOpen(false);
      navigate("/interviews", { replace: true });
    } catch (error) {
      console.error("Delete error:", error);
      toast.error("Failed to delete interview.");
    } finally {
      setLoading(false);
    }
  };

  const onSubmit = async (data) => {
    if (!userId) {
      toast.error("Please sign in to create an interview.");
      return;
    }

    try {
      setLoading(true);

      const resumeFields = resumeMeta?.resumeId
        ? {
            resumeId: resumeMeta.resumeId,
            resumeFilename: resumeMeta.resumeFilename || "resume.pdf",
            resumeSummaryMeta: {
              skillCount: resumeMeta.skillCount || 0,
              projectCount: resumeMeta.projectCount || 0,
              experienceCount: resumeMeta.experienceCount || 0,
              topSkills: resumeMeta.topSkills || [],
              projectNames: resumeMeta.projectNames || [],
            },
          }
        : {
            resumeId: null,
            resumeFilename: null,
            resumeSummaryMeta: null,
          };

      if (interview?.id) {
        const interviewRef = doc(db, "mockinterviews", interview.id);
        await updateDoc(interviewRef, {
          ...data,
          ...resumeFields,
          mode: interview.mode || "adaptive",
          updatedAt: serverTimestamp(),
        });
      } else {
        await addDoc(collection(db, "mockinterviews"), {
          ...data,
          ...resumeFields,
          userId,
          mode: "adaptive",
          questions: [],
          createdAt: serverTimestamp(),
        });
      }

      toast.success(getToastMessage.title, {
        description: getToastMessage.description,
      });

      navigate("/interviews", { replace: true });
    } catch (error) {
      console.error("Submission error:", error);
      toast.error("Could not save interview. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    form.reset(defaultValuesFor(interview));
    setResumeMeta(
      interview?.resumeId
        ? {
            resumeId: interview.resumeId,
            resumeFilename: interview.resumeFilename || "resume.pdf",
            ...(interview.resumeSummaryMeta || {}),
          }
        : null
    );
  }, [interview, form]);

  return (
    <>
      <SaveModal
        isOpen={deleteOpen}
        onClose={() => !loading && setDeleteOpen(false)}
        loading={loading}
        onConfirm={handleDelete}
        title="Delete this interview?"
        description="This permanently removes the interview and any saved feedback."
        confirmLabel="Delete"
      />
      <div className="m-6">
        <div className="w-full flex-col my-5 mx-5 space-y-4">
          <BreadCrumsCustom
            breadCrumbPage={breadCrumpPage}
            breadCrumpItems={[
              { label: "Mock Interviews", link: "/interviews" },
            ]}
          />
          <div className="mt-4 flex items-center justify-between w-full">
            <HeaderInterview title={title} subheading />
            {interview && (
              <Button
                type="button"
                variant="ghost"
                disabled={loading}
                onClick={() => setDeleteOpen(true)}
                aria-label="Delete interview"
              >
                <Trash2Icon className="mr-2 h-4 w-4 text-red-600" />
              </Button>
            )}
          </div>
        </div>
        <Separator className="my-2" />
        <FormProvider {...form}>
          <form
            onSubmit={form.handleSubmit(onSubmit)}
            className="w-full p-8 rounded-lg flex-col flex items-start justify-start gap-6 shadow-md"
          >
            <FormField
              control={form.control}
              name="position"
              render={({ field }) => (
                <FormItem className="w-full space-y-4">
                  <div className="w-full flex items-center justify-between">
                    <FormLabel className="font-semibold">
                      Job Role / Job Position
                    </FormLabel>
                    <FormMessage className="text-sm" />
                  </div>
                  <FormControl>
                    <Input
                      className="h-12"
                      disabled={loading}
                      placeholder="eg:- AI Engineer / Full Stack Developer"
                      {...field}
                    />
                  </FormControl>
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="description"
              render={({ field }) => (
                <FormItem className="w-full space-y-4">
                  <div className="w-full flex items-center justify-between">
                    <FormLabel className="font-semibold">
                      Job Description
                    </FormLabel>
                    <FormMessage className="text-sm" />
                  </div>
                  <FormControl>
                    <Textarea
                      className="h-24"
                      disabled={loading}
                      placeholder="eg:- describe the role responsibilities and key focus areas"
                      {...field}
                    />
                  </FormControl>
                </FormItem>
              )}
            />

            <div className="w-full grid grid-cols-1 md:grid-cols-3 gap-6">
              <FormField
                control={form.control}
                name="experience"
                render={({ field }) => (
                  <FormItem className="w-full space-y-4">
                    <div className="w-full flex items-center justify-between">
                      <FormLabel className="font-semibold">
                        Years of Experience
                      </FormLabel>
                      <FormMessage className="text-sm" />
                    </div>
                    <FormControl>
                      <Input
                        type="number"
                        min={0}
                        max={50}
                        className="h-12"
                        disabled={loading}
                        placeholder="eg:- 2"
                        {...field}
                      />
                    </FormControl>
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="interviewType"
                render={({ field }) => (
                  <FormItem className="w-full space-y-4">
                    <FormLabel className="font-semibold">Interview Type</FormLabel>
                    <Select
                      disabled={loading}
                      value={field.value}
                      onValueChange={field.onChange}
                    >
                      <FormControl>
                        <SelectTrigger className="h-12 w-full">
                          <SelectValue placeholder="Select interview type" />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        <SelectItem value="technical">Technical</SelectItem>
                        <SelectItem value="mixed">Mixed (Tech + Behavioral)</SelectItem>
                        <SelectItem value="behavioral">Behavioral</SelectItem>
                      </SelectContent>
                    </Select>
                    <FormMessage className="text-sm" />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="maxQuestions"
                render={({ field }) => (
                  <FormItem className="w-full space-y-4">
                    <FormLabel className="font-semibold">
                      Main Questions (2–10)
                    </FormLabel>
                    <FormControl>
                      <Input
                        type="number"
                        min={2}
                        max={10}
                        className="h-12"
                        disabled={loading}
                        {...field}
                      />
                    </FormControl>
                    <FormMessage className="text-sm" />
                  </FormItem>
                )}
              />
            </div>

            <FormField
              control={form.control}
              name="techStack"
              render={({ field }) => (
                <FormItem className="w-full space-y-4">
                  <div className="w-full flex items-center justify-between">
                    <FormLabel className="font-semibold">
                      Tech Stacks (comma-separated)
                    </FormLabel>
                    <FormMessage className="text-sm" />
                  </div>
                  <FormControl>
                    <Textarea
                      className="h-16"
                      disabled={loading}
                      placeholder="eg:- Python, FastAPI, RAG, React, SQL"
                      {...field}
                    />
                  </FormControl>
                </FormItem>
              )}
            />

            {/* Optional Resume Upload (PDF, processed in memory on backend) */}
            <div className="w-full rounded-lg border border-dashed border-violet-300 bg-violet-50/40 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <FileText className="h-4 w-4 text-violet-600" />
                  <span className="text-sm font-semibold text-gray-800">
                    Resume (Optional — PDF, max 5 MB)
                  </span>
                </div>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="application/pdf,.pdf"
                  onChange={handleResumeSelected}
                  disabled={loading || uploadingResume}
                  className="hidden"
                />
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={loading || uploadingResume}
                  onClick={() => fileInputRef.current?.click()}
                  className="bg-white"
                >
                  {uploadingResume ? (
                    <>
                      <Loader className="w-4 h-4 mr-2 animate-spin" />
                      Analyzing PDF...
                    </>
                  ) : (
                    <>
                      <Upload className="w-4 h-4 mr-2" />
                      {resumeMeta ? "Replace PDF" : "Upload Resume PDF"}
                    </>
                  )}
                </Button>
              </div>

              <p className="text-xs text-muted-foreground">
                Upload a text-based PDF resume to receive a balanced mix of core fundamentals and
                questions tailored to your actual skills and projects. Parsed securely on the
                backend — raw PDFs and full resume text are never stored in browser storage or
                Firestore.
              </p>

              {resumeError && (
                <p className="text-xs text-red-600 font-medium">{resumeError}</p>
              )}

              {resumeMeta && (
                <div className="rounded-md bg-white border border-violet-200 p-3 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <Badge className="bg-violet-600 text-white hover:bg-violet-600 shrink-0">
                        Resume Attached
                      </Badge>
                      <span className="text-xs font-medium text-gray-800 truncate">
                        {resumeMeta.resumeFilename}
                      </span>
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      disabled={loading || uploadingResume}
                      onClick={handleRemoveResume}
                      className="h-7 px-2 text-red-600 hover:text-red-700 hover:bg-red-50"
                      aria-label="Remove resume"
                    >
                      <X className="w-4 h-4" />
                    </Button>
                  </div>

                  <p className="text-xs text-gray-600">
                    Extracted {resumeMeta.skillCount || 0} skills · {resumeMeta.projectCount || 0} projects
                    {resumeMeta.experienceCount ? ` · ${resumeMeta.experienceCount} experience entries` : ""}
                  </p>

                  {Array.isArray(resumeMeta.topSkills) && resumeMeta.topSkills.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {resumeMeta.topSkills.map((skill) => (
                        <Badge key={skill} variant="outline" className="text-[11px] bg-violet-50 text-violet-800 border-violet-200">
                          {skill}
                        </Badge>
                      ))}
                    </div>
                  )}

                  {Array.isArray(resumeMeta.projectNames) && resumeMeta.projectNames.length > 0 && (
                    <p className="text-[11px] text-gray-500">
                      Projects: {resumeMeta.projectNames.join(", ")}
                    </p>
                  )}

                  {Array.isArray(resumeMeta.warnings) && resumeMeta.warnings.length > 0 && (
                    <p className="text-[11px] text-amber-700">
                      Note: {resumeMeta.warnings.join(" ")}
                    </p>
                  )}
                </div>
              )}
            </div>

            <p className="text-xs text-muted-foreground">
              Questions are generated dynamically one at a time during the live interview with
              contextual follow-ups, RAG grounding, and a 5-dimension rubric evaluation.
            </p>

            <div className="w-full flex items-center justify-end gap-6">
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={loading || uploadingResume}
                onClick={() => form.reset(defaultValuesFor(interview))}
              >
                Reset
              </Button>
              <Button
                type="submit"
                size="sm"
                disabled={!isValid || loading || uploadingResume}
              >
                {loading ? <LoaderPage message="Saving interview..." /> : actions}
              </Button>
            </div>
          </form>
        </FormProvider>
      </div>
    </>
  );
};

export default FormMockInterview;
