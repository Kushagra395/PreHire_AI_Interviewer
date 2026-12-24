import FormMockInterview from "@/components/FormMockInterview";
import { db } from "@/config/firebaseConfig";
import { useAuth } from "@clerk/clerk-react";
import { doc, getDoc } from "firebase/firestore";
import React, { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";

const CreateEditPage = () => {
  const [searchParams] = useSearchParams();
  const interviewId = searchParams.get("interviewId");
  const { userId } = useAuth();
  const navigate = useNavigate();
  const [interview, setInterview] = useState(null);

  useEffect(() => {
    const fetchInterview = async () => {
      if (!interviewId || !userId) return;
      try {
        const interviewDoc = await getDoc(doc(db, "mockinterviews", interviewId));
        if (interviewDoc.exists()) {
          const data = interviewDoc.data();
          if (data.userId && data.userId !== userId) {
            toast.error("You do not have access to this interview.");
            navigate("/interviews", { replace: true });
            return;
          }
          setInterview({ id: interviewDoc.id, ...data });
        }
      } catch (error) {
        console.error("Error loading interview for edit:", error);
      }
    };
    fetchInterview();
  }, [interviewId, userId, navigate]);

  return (
    <div className="my-4 flex-col w-full">
      <FormMockInterview interview={interview} />
    </div>
  );
};

export default CreateEditPage;
