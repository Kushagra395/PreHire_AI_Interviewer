import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "@clerk/clerk-react";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { TooltipButton } from "./toot-tipButton";
import { Newspaper, Pencil, Sparkles, Trash2 } from "lucide-react";
import {
  collection,
  deleteDoc,
  doc,
  getDocs,
  query,
  where,
  writeBatch,
} from "firebase/firestore";
import { db } from "@/config/firebaseConfig";
import { prehireApi } from "@/lib/api";
import { toast } from "sonner";
import SaveModal from "./SaveModal";

function InterviewPin({ interview, OnMockpage = false }) {
  const navigate = useNavigate();
  const { userId, getToken } = useAuth();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const handleDeleteInterview = async () => {
    if (!interview?.id) return;
    setDeleting(true);
    try {
      // Cascade-delete linked userAnswers belonging to this user & interview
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

      if (interview.resumeId) {
        const token = await getToken();
        if (token) {
          await prehireApi.deleteResume(interview.resumeId, token).catch(() => {});
        }
      }

      await deleteDoc(doc(db, "mockinterviews", interview.id));
      toast.success("Interview deleted successfully!");
      setConfirmOpen(false);
      navigate("/interviews", { replace: true });
    } catch (error) {
      console.error("Error deleting interview:", error);
      toast.error("Failed to delete interview.");
    } finally {
      setDeleting(false);
    }
  };

  const formatDate = (timestamp) => {
    if (!timestamp) return "No date set";
    if (timestamp.toDate) {
      return timestamp.toDate().toLocaleString();
    }
    return String(timestamp);
  };

  const techList = (interview?.techStack || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

  return (
    <>
      <SaveModal
        isOpen={confirmOpen}
        onClose={() => !deleting && setConfirmOpen(false)}
        loading={deleting}
        onConfirm={handleDeleteInterview}
        title="Delete this interview?"
        description="This will permanently delete the interview configuration and all saved feedback for it."
        confirmLabel="Delete"
      />
      <Card
        className={cn(
          OnMockpage ? "bg-purple-50" : "bg-gray-50 hover:bg-violet-50 shadow-xl "
        )}
      >
        <CardHeader>
          <div className="flex items-start justify-between gap-2">
            <CardTitle className="text-xl font-bold">
              {interview.position}
            </CardTitle>
            <div className="flex flex-wrap gap-1.5 justify-end">
              {interview.resumeId && (
                <Badge variant="outline" className="bg-violet-50 text-violet-700 border-violet-200">
                  Resume-aware
                </Badge>
              )}
              {interview.interviewType && (
                <Badge variant="outline" className="capitalize bg-white text-violet-700 border-violet-200">
                  {interview.interviewType}
                </Badge>
              )}
            </div>
          </div>
          <CardDescription className="w-full">
            {OnMockpage
              ? interview.description
              : (interview.description || "").substring(0, 120)}
            {OnMockpage || (interview.description || "").length <= 120 ? "" : "..."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="flex flex-wrap justify-start gap-2">
            {techList.map((word, index) => (
              <Badge
                key={index}
                variant="outline"
                className="bg-white text-black text-small hover:bg-violet-200 hover:border-violet-700"
              >
                {word}
              </Badge>
            ))}
          </div>
        </CardContent>
        <CardFooter
          className={cn(
            "w-full flex items-center mx-0.5 -my-3",
            OnMockpage ? "justify-end" : "justify-between"
          )}
        >
          <p className="text-[12px] text-muted-foreground truncate whitespace-nowrap">
            {formatDate(interview?.createdAt)}
          </p>

          {!OnMockpage && (
            <div className="flex items-center justify-center gap-1 p-1 rounded-lg bg-gray-200">
              <TooltipButton
                content="Start interview"
                buttonVariant="default"
                onClick={() => navigate(`/interview/${interview?.id}`)}
                buttonClassName="bg-green-50 hover:bg-green-200 text-green-700"
                icon={<Sparkles className="h-4 w-4" />}
              />

              <TooltipButton
                content="Feedback"
                buttonVariant="default"
                onClick={() => navigate(`/interview/feedback/${interview?.id}`)}
                buttonClassName="bg-blue-50 hover:bg-blue-200 text-blue-700"
                icon={<Newspaper className="h-4 w-4" />}
              />

              <TooltipButton
                content="Edit interview"
                buttonVariant="default"
                onClick={() => navigate(`/interview/edit/${interview.id}`)}
                buttonClassName="bg-yellow-50 hover:bg-yellow-200 text-yellow-700"
                icon={<Pencil className="h-4 w-4" />}
              />

              <TooltipButton
                content="Delete"
                buttonVariant="default"
                onClick={() => setConfirmOpen(true)}
                buttonClassName="bg-red-50 hover:bg-red-200 text-red-700"
                icon={<Trash2 className="h-4 w-4" />}
              />
            </div>
          )}
        </CardFooter>
      </Card>
    </>
  );
}

export default InterviewPin;
