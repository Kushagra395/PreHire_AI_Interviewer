import { db } from "@/config/firebaseConfig";
import { useAuth } from "@clerk/clerk-react";
import { doc, getDoc } from "firebase/firestore";
import React, { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import LoaderPage from "@/Pages/LoaderPage";
import CustomBreadCrumb from "../components/BreadCrumsCustom";
import { ShieldCheck } from "lucide-react";
import QuestionForm from "@/components/QuestionForm";

const StartInterviewQuestions = () => {
  const { id } = useParams();
  const { userId } = useAuth();
  const navigate = useNavigate();
  const [interview, setInterview] = useState(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    if (!id || !userId) return;

    const fetchInterview = async () => {
      setIsLoading(true);
      try {
        const docRef = doc(db, "mockinterviews", id);
        const docSnap = await getDoc(docRef);
        if (!docSnap.exists()) {
          toast.error("Interview not found.");
          navigate("/interviews", { replace: true });
          return;
        }
        const data = docSnap.data();
        if (data.userId && data.userId !== userId) {
          toast.error("You do not have access to this interview.");
          navigate("/interviews", { replace: true });
          return;
        }
        setInterview({ id: docSnap.id, ...data });
      } catch (error) {
        console.error("Error fetching interview:", error);
        toast.error("Failed to load interview.");
      } finally {
        setIsLoading(false);
      }
    };

    fetchInterview();
  }, [id, userId, navigate]);

  if (isLoading) return <LoaderPage />;

  return (
    <div className="w-full max-w-5xl mx-auto px-4 sm:px-6 py-6 md:py-8 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <CustomBreadCrumb
          breadCrumbPage="Live Session"
          breadCrumpItems={[
            { label: "Mock Interviews", link: "/interviews" },
            {
              label: interview?.position || "Interview",
              link: `/interview/${interview?.id || id}`,
            },
          ]}
        />
        {interview?.position && (
          <span className="text-xs font-medium text-slate-500">
            {interview.position}
          </span>
        )}
      </div>

      <div className="flex items-start gap-2.5 rounded-xl border border-violet-200/70 bg-violet-50/60 px-4 py-3 text-xs sm:text-sm text-slate-700">
        <ShieldCheck className="h-4 w-4 text-violet-600 mt-0.5 shrink-0" />
        <p className="leading-relaxed">
          Respond by voice or text. Follow-up questions adapt to your answers, and full feedback is
          revealed once the interview ends.{" "}
          <span className="text-slate-600">
            Webcam preview stays strictly local and is never recorded or scored.
          </span>
        </p>
      </div>

      {interview && (
        <QuestionForm interview={interview} questions={interview.questions || []} />
      )}
    </div>
  );
};

export default StartInterviewQuestions;
