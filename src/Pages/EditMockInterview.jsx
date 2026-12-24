import React, { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useAuth } from "@clerk/clerk-react";
import { doc, getDoc } from "firebase/firestore";
import { toast } from "sonner";
import { db } from "@/config/firebaseConfig";
import FormMockInterview from "../components/FormMockInterview";
import LoaderPage from "@/Pages/LoaderPage";

const EditMockInterview = () => {
  const { id } = useParams();
  const navigate = useNavigate();
  const { userId } = useAuth();
  const [interviewData, setInterviewData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!id || !userId) return;

    const fetchInterview = async () => {
      setLoading(true);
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
        setInterviewData({ id: docSnap.id, ...data });
      } catch (error) {
        console.error("Error fetching interview:", error);
        toast.error("Failed to load interview.");
      } finally {
        setLoading(false);
      }
    };

    fetchInterview();
  }, [id, userId, navigate]);

  if (loading) return <LoaderPage />;

  return <FormMockInterview interview={interviewData} />;
};

export default EditMockInterview;
