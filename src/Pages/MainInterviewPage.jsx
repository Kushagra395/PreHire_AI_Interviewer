import BreadCrumsCustom from "@/components/BreadCrumsCustom";
import { Button } from "@/components/button";
import InterviewPin from "@/components/InterviewPin";
import { db } from "@/config/firebaseConfig";
import { useAuth } from "@clerk/clerk-react";
import { doc, getDoc } from "firebase/firestore";
import { Camera, CameraOff, LightbulbIcon, Sparkles } from "lucide-react";
import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import Webcam from "react-webcam";
import LoaderPage from "@/Pages/LoaderPage";
import { toast } from "sonner";

const MainInterviewPage = () => {
  const { id } = useParams();
  const { userId } = useAuth();
  const navigate = useNavigate();
  const [interview, setInterview] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isWebCamEnable, setIsWebCamEnable] = useState(false);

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
        toast.error("Failed to load interview details.");
      } finally {
        setIsLoading(false);
      }
    };

    fetchInterview();
  }, [id, userId, navigate]);

  if (isLoading) return <LoaderPage />;

  return (
    <div className="flex flex-col w-full gap-5 py-5 p-7 my-5">
      <div className="flex items-center justify-between w-full gap-2">
        <BreadCrumsCustom
          breadCrumbPage={interview ? interview.position : "Interview"}
          breadCrumpItems={[{ label: "Mock Interviews", link: "/interviews" }]}
        />

        {interview && (
          <Link to={`/interview/${interview.id}/start`}>
            <Button className="mx-10 hover:bg-violet-600 bg-black" size="sm">
              Start
              <Sparkles className="ml-2 h-4 w-4" />
            </Button>
          </Link>
        )}
      </div>

      {interview && <InterviewPin interview={interview} OnMockpage />}

      <div className="w-full">
        <Alert className="bg-sky-100 border border-sky-200 p-4 rounded-lg flex items-start gap-2">
          <LightbulbIcon className="h-4 w-4 b-0 p-0 text-sky-600 mt-0.5 shrink-0" />
          <div>
            <AlertTitle className="text-sky-800 font-extrabold">
              Important Note
            </AlertTitle>
            <AlertDescription className="text-sm text-sky-700 mt-1 leading-relaxed">
              This interview uses a <strong>multi-turn AI interviewer</strong> that asks one question at a time,
              listens or accepts typed answers, and asks contextual follow-up questions based on your response.{" "}
              <strong>Privacy:</strong>{" "}
              <span className="font-medium">
                Your webcam is preview-only — video is never recorded, uploaded, or scored by the AI.
              </span>{" "}
              You can enable or disable it anytime.
            </AlertDescription>
          </div>
        </Alert>

        <div className="flex flex-col items-center justify-center w-full mt-6 gap-4">
          <div className="relative w-[400px] h-[400px] max-w-full md:max-w-md aspect-video bg-white border border-gray-300 shadow-md rounded-xl flex items-center justify-center overflow-hidden transition-all duration-500 ease-in-out">
            {isWebCamEnable ? (
              <Webcam
                onUserMedia={() => setIsWebCamEnable(true)}
                onUserMediaError={() => {
                  setIsWebCamEnable(false);
                  toast.error("Could not access webcam. Check browser permissions.");
                }}
                className="w-full h-full object-cover"
              />
            ) : (
              <div className="flex flex-col items-center justify-center text-center text-gray-500 px-4">
                <CameraOff className="w-12 h-12 md:w-16 md:h-16 mb-3 text-gray-400" />
                <p className="text-sm font-medium">Webcam is disabled</p>
                <p className="text-xs text-muted-foreground">
                  Click the button below to enable local preview
                </p>
              </div>
            )}
          </div>

          <Button
            onClick={() => setIsWebCamEnable(!isWebCamEnable)}
            className="hover:bg-violet-500 bg-black text-white rounded-md px-4 py-2 w-full md:w-auto"
          >
            {isWebCamEnable ? (
              <>
                <CameraOff className="h-4 w-4 mr-2" />
                Disable Webcam
              </>
            ) : (
              <>
                <Camera className="h-4 w-4 mr-2" />
                Enable Webcam
              </>
            )}
          </Button>
        </div>
      </div>
    </div>
  );
};

export default MainInterviewPage;
