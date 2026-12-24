import React, { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "@clerk/clerk-react";
import { useNavigate } from "react-router-dom";
import {
  addDoc,
  collection,
  serverTimestamp,
} from "firebase/firestore";
import { db } from "@/config/firebaseConfig";
import { prehireApi } from "@/lib/api";
import { cn } from "@/lib/utils";
import { TooltipButton } from "./toot-tipButton";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Flag,
  History,
  Loader,
  RotateCcw,
  Sparkles,
  Volume2,
  VolumeX,
} from "lucide-react";
import RecordAnswer from "./RecordAnswer";
import SaveModal from "./SaveModal";
import { Badge } from "@/components/ui/badge";
import { Button } from "./button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { toast } from "sonner";

const sessionStorageKey = (interviewId) => `prehire_active_session_${interviewId}`;

const DIFFICULTY_STYLES = {
  easy: { pill: "bg-emerald-50 text-emerald-700 border-emerald-200", dot: "bg-emerald-500" },
  medium: { pill: "bg-amber-50 text-amber-700 border-amber-200", dot: "bg-amber-500" },
  hard: { pill: "bg-rose-50 text-rose-700 border-rose-200", dot: "bg-rose-500" },
};

const QuestionForm = ({ interview, questions = [] }) => {
  const { userId, isLoaded, isSignedIn, getToken } = useAuth();
  const navigate = useNavigate();

  const [isWebCamEnable, setIsWebCamEnable] = useState(false);
  const [playingId, setPlayingId] = useState(null);
  const speechRef = useRef(null);
  const initializedForIdRef = useRef(null);
  const submittingRef = useRef(false);

  // Adaptive multi-turn state
  const [sessionState, setSessionState] = useState(null);
  const [starting, setStarting] = useState(true);
  const [startError, setStartError] = useState("");
  const [processingTurn, setProcessingTurn] = useState(false);
  const [completing, setCompleting] = useState(false);
  const [confirmEndOpen, setConfirmEndOpen] = useState(false);
  const [turnHistory, setTurnHistory] = useState([]);
  const [historyExpanded, setHistoryExpanded] = useState(false);
  const [resumedSession, setResumedSession] = useState(false);

  // Optional legacy fallback toggle for interviews with pre-generated static questions
  const hasLegacyQuestions = Array.isArray(questions) && questions.length > 0;
  const [legacyMode, setLegacyMode] = useState(false);
  const [activeTab, setActiveTab] = useState(questions[0]?.question || "");
  const [answeredLegacy, setAnsweredLegacy] = useState(new Set());

  const stopSpeech = useCallback(() => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setPlayingId(null);
    speechRef.current = null;
  }, []);

  useEffect(() => () => stopSpeech(), [stopSpeech]);

  const handleToggleSpeech = (text, idKey) => {
    if (!text) return;
    if (playingId === idKey) {
      stopSpeech();
      return;
    }
    stopSpeech();
    if ("speechSynthesis" in window) {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.onend = () => {
        setPlayingId(null);
        speechRef.current = null;
      };
      utterance.onerror = () => {
        setPlayingId(null);
        speechRef.current = null;
      };
      speechRef.current = utterance;
      setPlayingId(idKey);
      window.speechSynthesis.speak(utterance);
    } else {
      toast.info("Text-to-speech is not supported in this browser.");
    }
  };

  const clearStoredSession = useCallback((interviewId) => {
    try {
      sessionStorage.removeItem(sessionStorageKey(interviewId));
    } catch {
      // ignore storage errors
    }
  }, []);

  const saveStoredSession = useCallback((interviewId, sessionId) => {
    try {
      sessionStorage.setItem(sessionStorageKey(interviewId), sessionId);
    } catch {
      // ignore storage errors
    }
  }, []);

  const hydrateExistingSession = useCallback((existing, isResumed) => {
    const answeredTurns = (existing.turns || [])
      .filter((t) => t.answer && t.answer.trim())
      .map((t) => ({
        question: t.question,
        answer: t.answer,
        topic: t.topic,
        difficulty: t.difficulty,
        isFollowUp: t.is_follow_up,
        questionNumber: t.question_number,
      }));
    saveStoredSession(interview.id, existing.session_id);
    setSessionState({
      session_id: existing.session_id,
      status: existing.status,
      introduction: existing.introduction,
      current_question: existing.current_question,
      current_topic: existing.current_topic,
      current_difficulty: existing.current_difficulty,
      main_questions_asked: existing.main_questions_asked,
      max_main_questions: existing.max_main_questions,
      is_follow_up: existing.current_is_follow_up,
      follow_up_count_current: existing.follow_up_count_current,
      closing_message: existing.closing_message,
      resume_aware: Boolean(existing.resume_profile),
    });
    setTurnHistory(answeredTurns);
    setResumedSession(Boolean(isResumed && existing.status === "in_progress"));
    setLegacyMode(false);
  }, [interview?.id, saveStoredSession]);

  const initOrResumeAdaptiveSession = useCallback(
    async ({ forceNew = false } = {}) => {
      if (!interview?.id) return;
      setStarting(true);
      setStartError("");
      setResumedSession(false);

      try {
        const token = await getToken();
        if (!token) {
          throw new Error("Could not retrieve Clerk session token. Please sign in again.");
        }

        // Recover existing in_progress OR completed session from SQLite unless user explicitly starts a new one
        if (!forceNew) {
          let savedSessionId = null;
          try {
            savedSessionId = sessionStorage.getItem(sessionStorageKey(interview.id));
          } catch {
            savedSessionId = null;
          }

          if (savedSessionId) {
            try {
              const existing = await prehireApi.getInterviewSession(savedSessionId, token);
              if (existing && (existing.status === "in_progress" || existing.status === "completed")) {
                hydrateExistingSession(existing, true);
                return;
              }
              clearStoredSession(interview.id);
            } catch (resumeErr) {
              console.warn("Stored session unavailable, checking backend history:", resumeErr?.message);
              clearStoredSession(interview.id);
            }
          }

          // Fallback to server-persisted session list for this interview card (survives cleared tab/storage & navigation)
          try {
            const summaries = await prehireApi.listInterviews(token, interview.id);
            if (Array.isArray(summaries) && summaries.length > 0) {
              const latest = summaries[0];
              const existing = await prehireApi.getInterviewSession(latest.session_id, token);
              if (existing && (existing.status === "in_progress" || existing.status === "completed")) {
                hydrateExistingSession(existing, true);
                return;
              }
            }
          } catch (listErr) {
            console.warn("Could not check persisted sessions:", listErr?.message);
          }
        } else {
          clearStoredSession(interview.id);
        }

        const data = await prehireApi.startInterview(
          {
            job_role: interview.position,
            job_description: interview.description || `Interview for ${interview.position}`,
            experience_years: Number(interview.experience) || 0,
            tech_stack: interview.techStack || interview.position,
            interview_type: interview.interviewType || "technical",
            max_main_questions: Number(interview.maxQuestions) || 5,
            mock_interview_id: interview.id,
            resume_id: interview.resumeId || undefined,
          },
          token
        );
        saveStoredSession(interview.id, data.session_id);
        setSessionState(data);
        setTurnHistory([]);
        setLegacyMode(false);
      } catch (err) {
        console.error("Failed to start adaptive interview:", err);
        setStartError(
          err?.message || "Failed to connect to the PreHire AI backend."
        );
      } finally {
        setStarting(false);
      }
    },
    [interview, getToken, clearStoredSession, saveStoredSession, hydrateExistingSession]
  );

  // Guard against React StrictMode double-POST, auth-load race, and prop reference changes
  useEffect(() => {
    if (!interview?.id || !isLoaded || !isSignedIn) return;
    if (initializedForIdRef.current === interview.id) return;
    initializedForIdRef.current = interview.id;
    initOrResumeAdaptiveSession({ forceNew: false });
  }, [interview?.id, isLoaded, isSignedIn, initOrResumeAdaptiveSession]);

  const handleRetryStart = () => {
    initializedForIdRef.current = interview?.id || null;
    initOrResumeAdaptiveSession({ forceNew: false });
  };

  const handleStartNewSession = () => {
    initializedForIdRef.current = interview?.id || null;
    initOrResumeAdaptiveSession({ forceNew: true });
  };

  const handleAdaptiveSubmitAnswer = async (answerText) => {
    if (!sessionState || sessionState.status === "completed") return false;
    // Synchronous mutex prevents accidental double-submission before React re-renders
    if (submittingRef.current) return false;
    submittingRef.current = true;

    stopSpeech();
    setProcessingTurn(true);

    const activeQuestion = sessionState.current_question;
    const activeTopic = sessionState.current_topic;
    const activeDifficulty = sessionState.current_difficulty;
    const activeIsFollowUp = sessionState.is_follow_up;
    const activeQuestionNumber = sessionState.main_questions_asked;

    try {
      const token = await getToken();
      if (!token) {
        throw new Error("Your Clerk session expired. Please sign in again.");
      }

      const recentContext = turnHistory
        .slice(-3)
        .map((item) => `Q (${item.topic}): ${item.question}\nA: ${item.answer}`)
        .join("\n\n");

      // 1. Evaluate the answer internally (stored for final FeedbackPage ONLY — never shown mid-interview)
      const evaluation = await prehireApi.evaluateAnswer(
        {
          question: activeQuestion,
          user_answer: answerText,
          job_role: interview.position,
          tech_stack: interview.techStack || "",
          experience_years: Number(interview.experience) || 0,
          session_id: sessionState.session_id,
          conversation_context: recentContext || undefined,
        },
        token
      );

      // 2. Persist answer + full rubric evaluation to Firestore `userAnswers`
      await addDoc(collection(db, "userAnswers"), {
        mockIdRef: interview.id,
        sessionId: sessionState.session_id,
        userId,
        question: activeQuestion,
        user_ans: answerText,
        correct_ans: evaluation.ideal_answer,
        feedback: evaluation.reasoning_summary,
        rating: evaluation.overall_score,
        rubricScores: {
          technical_correctness: evaluation.technical_correctness,
          conceptual_understanding: evaluation.conceptual_understanding,
          depth: evaluation.depth,
          clarity: evaluation.clarity,
          communication: evaluation.communication,
        },
        strengths: evaluation.strengths || [],
        improvements: evaluation.improvements || [],
        reasoningSummary: evaluation.reasoning_summary,
        retrievedContext: (evaluation.retrieved_context || []).map((r) => ({
          id: r.id,
          topic: r.topic,
          subtopic: r.subtopic,
          similarity_score: r.similarity_score,
        })),
        topic: activeTopic,
        difficulty: activeDifficulty,
        isFollowUp: activeIsFollowUp,
        rubricVersion: evaluation.rubric_version || "v1-5dim-1to10",
        createdAt: serverTimestamp(),
      });

      // Keep Session History blind — no score, rubric, strengths, weaknesses, or ideal answer
      setTurnHistory((prev) => [
        ...prev,
        {
          question: activeQuestion,
          answer: answerText,
          topic: activeTopic,
          difficulty: activeDifficulty,
          isFollowUp: activeIsFollowUp,
          questionNumber: activeQuestionNumber,
        },
      ]);

      // 3. Advance the multi-turn interview state machine
      const nextTurn = await prehireApi.submitInterviewTurn(
        {
          session_id: sessionState.session_id,
          answer: answerText,
        },
        token
      );

      if (nextTurn.status === "completed" || nextTurn.action === "complete") {
        // Keep session_id stored so refreshing or revisiting never restarts Question 1
        saveStoredSession(interview.id, sessionState.session_id);
        setSessionState((prev) => ({
          ...prev,
          status: "completed",
          closing_message: nextTurn.question,
          main_questions_asked: nextTurn.main_questions_asked,
          max_main_questions: nextTurn.max_main_questions,
        }));
        toast.success("Interview completed!", {
          description: "Your responses are saved. Click End Interview & View Feedback to see your full report.",
        });
      } else {
        setSessionState((prev) => ({
          ...prev,
          status: nextTurn.status,
          current_question: nextTurn.question,
          current_topic: nextTurn.topic,
          current_difficulty: nextTurn.difficulty,
          is_follow_up: nextTurn.is_follow_up,
          follow_up_count_current: nextTurn.follow_up_count_current,
          main_questions_asked: nextTurn.main_questions_asked,
          max_main_questions: nextTurn.max_main_questions,
        }));
        toast.success(
          nextTurn.is_follow_up
            ? "Answer saved — follow-up question ready."
            : "Answer saved — next question ready."
        );
      }

      return true;
    } catch (err) {
      console.error("Failed to process interview turn:", err);
      toast.error("Could not save your answer", {
        description: err?.message || "Please try submitting again.",
      });
      return false;
    } finally {
      submittingRef.current = false;
      setProcessingTurn(false);
    }
  };

  const handleConfirmEndInterview = async () => {
    stopSpeech();
    setConfirmEndOpen(false);
    setCompleting(true);
    const sid = sessionState?.session_id;
    const feedbackUrl = sid
      ? `/interview/feedback/${interview.id}?session=${encodeURIComponent(sid)}`
      : `/interview/feedback/${interview.id}`;

    try {
      if (sid && sessionState.status !== "completed") {
        const token = await getToken();
        if (token) {
          await prehireApi.completeInterview({ session_id: sid }, token);
        }
      }
      if (sid) {
        saveStoredSession(interview.id, sid);
      }
      setSessionState((prev) => (prev ? { ...prev, status: "completed" } : prev));
      navigate(feedbackUrl);
    } catch (err) {
      console.error("Error completing session:", err);
      toast.warning("Session ended locally — navigating to saved feedback.", {
        description: err?.message,
      });
      if (sid) {
        saveStoredSession(interview.id, sid);
      }
      navigate(feedbackUrl);
    } finally {
      setCompleting(false);
    }
  };

  const handleEndButtonClick = () => {
    if (!sessionState) return;
    if (sessionState.status === "completed") {
      handleConfirmEndInterview();
      return;
    }
    setConfirmEndOpen(true);
  };

  const handleLegacySubmitAnswer = async (tab, answerText) => {
    if (submittingRef.current) return false;
    submittingRef.current = true;
    stopSpeech();
    setProcessingTurn(true);
    try {
      const token = await getToken();
      if (!token) {
        throw new Error("Your Clerk session expired. Please sign in again.");
      }
      const evaluation = await prehireApi.evaluateAnswer(
        {
          question: tab.question,
          user_answer: answerText,
          job_role: interview.position,
          tech_stack: interview.techStack || "",
          experience_years: Number(interview.experience) || 0,
          reference_answer: tab.answer || undefined,
        },
        token
      );
      await addDoc(collection(db, "userAnswers"), {
        mockIdRef: interview.id,
        userId,
        question: tab.question,
        user_ans: answerText,
        correct_ans: evaluation.ideal_answer,
        feedback: evaluation.reasoning_summary,
        rating: evaluation.overall_score,
        rubricScores: {
          technical_correctness: evaluation.technical_correctness,
          conceptual_understanding: evaluation.conceptual_understanding,
          depth: evaluation.depth,
          clarity: evaluation.clarity,
          communication: evaluation.communication,
        },
        strengths: evaluation.strengths || [],
        improvements: evaluation.improvements || [],
        reasoningSummary: evaluation.reasoning_summary,
        retrievedContext: (evaluation.retrieved_context || []).map((r) => ({
          id: r.id,
          topic: r.topic,
          subtopic: r.subtopic,
          similarity_score: r.similarity_score,
        })),
        rubricVersion: evaluation.rubric_version || "v1-5dim-1to10",
        createdAt: serverTimestamp(),
      });

      const updated = new Set([...answeredLegacy, tab.question]);
      setAnsweredLegacy(updated);
      toast.success("Answer saved! Complete all questions to view your feedback report.");

      const currentIndex = questions.findIndex((q) => q.question === tab.question);
      if (currentIndex < questions.length - 1) {
        setActiveTab(questions[currentIndex + 1].question);
      }
      return true;
    } catch (err) {
      toast.error("Could not save answer", { description: err?.message });
      return false;
    } finally {
      submittingRef.current = false;
      setProcessingTurn(false);
    }
  };

  if (legacyMode && hasLegacyQuestions) {
    return (
      <div className="w-full rounded-2xl border border-slate-200/90 bg-slate-50/70 p-4 sm:p-6 space-y-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Badge variant="outline" className="bg-amber-50 text-amber-800 border-amber-200">
            Saved Question Mode ({answeredLegacy.size}/{questions.length} answered)
          </Badge>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" onClick={handleStartNewSession}>
              Switch to Adaptive Mode
            </Button>
            <Button
              size="sm"
              className="bg-violet-600 text-white hover:bg-violet-700"
              onClick={() => navigate(`/interview/feedback/${interview.id}`)}
            >
              End Interview &amp; View Feedback
            </Button>
          </div>
        </div>

        <Tabs
          value={activeTab}
          onValueChange={(val) => {
            stopSpeech();
            setActiveTab(val);
          }}
          className="w-full space-y-5"
        >
          <TabsList className="bg-white border border-slate-200/80 w-full flex flex-wrap items-center justify-center gap-1.5 p-1.5 rounded-xl h-auto">
            {questions.map((tab, i) => (
              <TabsTrigger
                key={tab.question}
                value={tab.question}
                className={cn(
                  "rounded-lg data-[state=active]:bg-violet-600 data-[state=active]:text-white text-xs px-3 py-1.5 whitespace-nowrap",
                  answeredLegacy.has(tab.question) && "border border-emerald-300"
                )}
              >
                <span className="md:hidden">Q{i + 1}</span>
                <span className="hidden md:inline">Question {i + 1}</span>
              </TabsTrigger>
            ))}
          </TabsList>

          {questions.map((tab, i) => {
            const key = `legacy-${i}`;
            return (
              <TabsContent key={key} value={tab.question} className="space-y-5 mt-0">
                <div className="rounded-2xl border border-slate-200/90 border-l-4 border-l-violet-500 bg-white p-6 shadow-xs flex items-start justify-between gap-4">
                  <p className="text-lg sm:text-xl font-medium text-slate-900 leading-relaxed break-words">
                    {tab.question}
                  </p>
                  <TooltipButton
                    content={playingId === key ? "Stop Reading" : "Read Aloud"}
                    buttonClassName="h-9 w-9 rounded-full shrink-0 bg-slate-50 hover:bg-violet-50 text-slate-600 hover:text-violet-700"
                    icon={
                      playingId === key ? (
                        <VolumeX className="w-4 h-4 text-violet-700" />
                      ) : (
                        <Volume2 className="w-4 h-4" />
                      )
                    }
                    onClick={() => handleToggleSpeech(tab.question, key)}
                  />
                </div>
                <RecordAnswer
                  questionKey={key}
                  isWebCamEnable={isWebCamEnable}
                  setIsWebCamEnable={setIsWebCamEnable}
                  isProcessing={processingTurn}
                  onSubmitAnswer={(ans) => handleLegacySubmitAnswer(tab, ans)}
                  submitLabel="Save Answer & Next"
                />
              </TabsContent>
            );
          })}
        </Tabs>
      </div>
    );
  }

  if (starting) {
    return (
      <div className="w-full rounded-2xl border border-slate-200/90 bg-white p-12 flex flex-col items-center justify-center gap-3 shadow-xs">
        <div className="h-12 w-12 rounded-full bg-violet-50 flex items-center justify-center">
          <Loader className="w-6 h-6 animate-spin text-violet-600" />
        </div>
        <p className="text-sm font-medium text-slate-800">
          Preparing your interview session...
        </p>
        <p className="text-xs text-slate-400">
          Setting up your first question
        </p>
      </div>
    );
  }

  if (startError) {
    return (
      <div className="w-full rounded-2xl border border-rose-200 bg-rose-50/70 p-6 space-y-4">
        <div className="flex items-start gap-3 text-rose-800">
          <AlertCircle className="w-5 h-5 mt-0.5 shrink-0" />
          <div>
            <h3 className="font-semibold text-sm sm:text-base">
              Unable to start interview session
            </h3>
            <p className="text-sm mt-1 text-rose-700">{startError}</p>
          </div>
        </div>
        <div className="flex flex-wrap gap-3">
          <Button onClick={handleRetryStart} className="rounded-xl bg-violet-600 hover:bg-violet-700 text-white">
            <RotateCcw className="w-4 h-4 mr-2" />
            Retry Connection
          </Button>
          {hasLegacyQuestions && (
            <Button variant="outline" className="rounded-xl bg-white" onClick={() => setLegacyMode(true)}>
              Use Saved Questions
            </Button>
          )}
        </div>
      </div>
    );
  }

  if (!sessionState) return null;

  // Monotonic progress bar: never moves backward on a follow-up question
  const totalMain = Math.max(1, sessionState.max_main_questions);
  const completedSteps =
    sessionState.status === "completed"
      ? totalMain
      : Math.max(
          0,
          sessionState.main_questions_asked - 1 + (sessionState.is_follow_up ? 0.5 : 0)
        );
  const progressPct = Math.min(100, Math.round((completedSteps / totalMain) * 100));

  const mainAnsweredCount = new Set(
    turnHistory.filter((t) => !t.isFollowUp).map((t) => t.questionNumber)
  ).size;
  const remainingMain = Math.max(0, totalMain - mainAnsweredCount);

  if (sessionState.status === "completed") {
    return (
      <div className="w-full rounded-2xl border border-slate-200/90 bg-white p-8 sm:p-12 shadow-sm">
        <div className="flex flex-col items-center text-center max-w-xl mx-auto space-y-4">
          <div className="h-14 w-14 rounded-full bg-emerald-50 border border-emerald-200 flex items-center justify-center">
            <CheckCircle2 className="w-7 h-7 text-emerald-600" />
          </div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">
            Interview Completed
          </h2>
          <p className="text-sm sm:text-base text-slate-600 leading-relaxed">
            {sessionState.closing_message ||
              "Great work! All of your answers have been saved. Review your full rubric breakdown and improvement suggestions on the feedback page."}
          </p>
          <p className="text-xs font-medium text-slate-400">
            {turnHistory.length} {turnHistory.length === 1 ? "response" : "responses"} recorded across{" "}
            {sessionState.main_questions_asked} main {sessionState.main_questions_asked === 1 ? "question" : "questions"}
          </p>
          <div className="flex flex-wrap justify-center gap-3 pt-2">
            <Button
              type="button"
              onClick={handleConfirmEndInterview}
              disabled={completing}
              className="h-11 rounded-xl bg-violet-600 hover:bg-violet-700 text-white px-6 shadow-xs"
            >
              End Interview &amp; View Feedback
              <ArrowRight className="w-4 h-4 ml-2" />
            </Button>
            <Button
              type="button"
              variant="outline"
              onClick={handleStartNewSession}
              className="h-11 rounded-xl border-slate-200 text-slate-700 px-5"
            >
              Practice Another Session
            </Button>
          </div>
        </div>
      </div>
    );
  }

  const questionKey = `${sessionState.session_id}-${sessionState.main_questions_asked}-${sessionState.is_follow_up ? "fu" : "main"}`;
  const diffKey = (sessionState.current_difficulty || "medium").toLowerCase();
  const diffStyle = DIFFICULTY_STYLES[diffKey] || DIFFICULTY_STYLES.medium;

  return (
    <>
      <SaveModal
        isOpen={confirmEndOpen}
        onClose={() => !completing && setConfirmEndOpen(false)}
        loading={completing}
        onConfirm={handleConfirmEndInterview}
        title="End interview early?"
        description={`This interview is incomplete (${mainAnsweredCount} of ${totalMain} main questions answered, ${remainingMain} remaining). Ending now will finish the session and generate your feedback report using only the answers you have submitted so far.`}
        confirmLabel="End Interview & View Feedback"
      />

      <div className="w-full space-y-5">
        {/* Session Header & Progress Strip */}
        <div className="rounded-2xl border border-slate-200/90 bg-white px-5 py-4 shadow-xs space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center rounded-lg bg-slate-900 px-2.5 py-1 text-xs font-semibold text-white tabular-nums">
                Question {sessionState.main_questions_asked} of {sessionState.max_main_questions}
              </span>
              <Badge variant="outline" className="rounded-lg bg-slate-50 text-slate-700 border-slate-200 font-medium">
                {sessionState.current_topic}
              </Badge>
              <Badge variant="outline" className={cn("rounded-lg capitalize font-medium gap-1.5", diffStyle.pill)}>
                <span className={cn("h-1.5 w-1.5 rounded-full", diffStyle.dot)} />
                {sessionState.current_difficulty}
              </Badge>
              {sessionState.resume_aware && (
                <Badge variant="outline" className="rounded-lg bg-violet-50 text-violet-700 border-violet-200 font-medium">
                  Resume-aware
                </Badge>
              )}
              {sessionState.is_follow_up && (
                <Badge variant="outline" className="rounded-lg bg-amber-50 text-amber-800 border-amber-200 font-medium">
                  <Sparkles className="w-3 h-3 mr-1" />
                  Follow-up
                </Badge>
              )}
              {resumedSession && (
                <Badge variant="outline" className="rounded-lg bg-emerald-50 text-emerald-700 border-emerald-200 font-medium">
                  Resumed
                </Badge>
              )}
            </div>

            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={processingTurn || completing}
              onClick={handleEndButtonClick}
              className="rounded-lg border-slate-200 text-slate-600 hover:bg-rose-50 hover:text-rose-700 hover:border-rose-200"
            >
              <Flag className="w-3.5 h-3.5 mr-1.5" />
              {completing ? "Finishing..." : "End Interview"}
            </Button>
          </div>

          <div className="flex items-center gap-3">
            <div className="flex-1 h-1.5 bg-slate-100 rounded-full overflow-hidden">
              <div
                className="h-full bg-violet-600 rounded-full transition-all duration-500 ease-out"
                style={{ width: `${progressPct}%` }}
              />
            </div>
            <span className="text-[11px] font-medium tabular-nums text-slate-400 shrink-0">
              {progressPct}%
            </span>
          </div>
        </div>

        {/* Welcoming Intro (only before Turn 1 answer) */}
        {turnHistory.length === 0 && sessionState.introduction && (
          <div className="rounded-xl border border-slate-200/80 bg-slate-50/80 px-4 py-3 text-sm text-slate-600 leading-relaxed">
            {sessionState.introduction}
          </div>
        )}

        {/* Active Processing Banner */}
        {processingTurn && (
          <div className="rounded-xl border border-violet-200 bg-violet-50 px-4 py-3 text-xs sm:text-sm text-violet-900 flex items-center gap-2.5">
            <Loader className="w-4 h-4 animate-spin text-violet-600 shrink-0" />
            <span>
              Saving your response and preparing your next question...
            </span>
          </div>
        )}

        {/* Focal Interview Question Card (zero RAG debug info shown to candidate) */}
        <div
          className={cn(
            "rounded-2xl border border-slate-200/90 border-l-4 bg-white p-6 sm:p-8 shadow-sm transition-colors",
            sessionState.is_follow_up ? "border-l-amber-400" : "border-l-violet-500"
          )}
        >
          <div className="flex items-start justify-between gap-4">
            <div className="space-y-2.5 flex-1">
              <p
                className={cn(
                  "text-[11px] font-semibold uppercase tracking-[0.1em]",
                  sessionState.is_follow_up ? "text-amber-700" : "text-violet-600"
                )}
              >
                {sessionState.is_follow_up ? "Contextual Follow-up" : "Interview Question"}
              </p>
              <h1 className="text-lg sm:text-xl md:text-[22px] font-medium text-slate-900 leading-[1.55] tracking-[-0.01em] break-words">
                {sessionState.current_question}
              </h1>
            </div>

            <TooltipButton
              content={playingId === questionKey ? "Stop Reading" : "Read Aloud"}
              buttonVariant="ghost"
              buttonClassName={cn(
                "h-10 w-10 rounded-full shrink-0 border transition-colors",
                playingId === questionKey
                  ? "bg-violet-600 text-white border-violet-600 hover:bg-violet-700"
                  : "bg-slate-50 text-slate-600 border-slate-200/80 hover:bg-violet-50 hover:text-violet-700 hover:border-violet-200"
              )}
              icon={
                playingId === questionKey ? (
                  <VolumeX className="w-4 h-4" />
                ) : (
                  <Volume2 className="w-4 h-4" />
                )
              }
              onClick={() => handleToggleSpeech(sessionState.current_question, questionKey)}
            />
          </div>
        </div>

        {/* Answer Composer & Voice Controls */}
        <RecordAnswer
          questionKey={questionKey}
          isWebCamEnable={isWebCamEnable}
          setIsWebCamEnable={setIsWebCamEnable}
          isProcessing={processingTurn}
          onSubmitAnswer={handleAdaptiveSubmitAnswer}
          submitLabel="Save Answer & Next"
        />

        {/* Collapsible Blind Session History (no scores, rubrics, or feedback before completion) */}
        {turnHistory.length > 0 && (
          <div className="rounded-2xl border border-slate-200/90 bg-white overflow-hidden shadow-xs">
            <button
              type="button"
              onClick={() => setHistoryExpanded((v) => !v)}
              className="w-full flex items-center justify-between px-5 py-3.5 text-left hover:bg-slate-50 transition-colors"
            >
              <span className="inline-flex items-center gap-2 text-sm font-semibold text-slate-700">
                <History className="w-4 h-4 text-slate-400" />
                Session History
                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600 tabular-nums">
                  {turnHistory.length} saved
                </span>
              </span>
              {historyExpanded ? (
                <ChevronUp className="w-4 h-4 text-slate-400" />
              ) : (
                <ChevronDown className="w-4 h-4 text-slate-400" />
              )}
            </button>

            {historyExpanded && (
              <div className="border-t border-slate-100 divide-y divide-slate-100 max-h-80 overflow-y-auto">
                {turnHistory.map((item, idx) => (
                  <div
                    key={`${item.question}-${idx}`}
                    className="px-5 py-4 space-y-1.5 text-xs sm:text-sm"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-800">
                        {item.isFollowUp ? "Follow-up" : `Question ${item.questionNumber || idx + 1}`}
                        <span className="text-slate-400 font-normal"> · {item.topic}</span>
                      </span>
                      <Badge
                        variant="outline"
                        className={cn(
                          "text-[10px] font-medium",
                          item.isFollowUp
                            ? "bg-amber-50 text-amber-800 border-amber-200"
                            : "bg-slate-50 text-slate-600 border-slate-200"
                        )}
                      >
                        {item.isFollowUp ? "Follow-up" : "Saved"}
                      </Badge>
                    </div>
                    <p className="text-slate-700 leading-relaxed">
                      <span className="font-medium text-slate-500">Interviewer:</span> {item.question}
                    </p>
                    <p className="text-slate-600 leading-relaxed">
                      <span className="font-medium text-slate-500">Your answer:</span> {item.answer}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </>
  );
};

export default QuestionForm;
