import { db } from "@/config/firebaseConfig";
import { useAuth } from "@clerk/clerk-react";
import {
  collection,
  doc,
  getDoc,
  getDocs,
  query,
  where,
} from "firebase/firestore";
import React, { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import LoaderPage from "./LoaderPage";
import CustomBreadCrumb from "../components/BreadCrumsCustom";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/button";
import { cn } from "@/lib/utils";
import {
  AlertCircle,
  ArrowLeft,
  BookOpen,
  CheckCircle2,
  FileText,
  Lightbulb,
  MessageSquareText,
  Sparkles,
} from "lucide-react";

const RUBRIC_LABELS = [
  { key: "technical_correctness", label: "Technical Accuracy" },
  { key: "conceptual_understanding", label: "Conceptual Understanding" },
  { key: "depth", label: "Depth" },
  { key: "clarity", label: "Clarity" },
  { key: "communication", label: "Communication" },
];

const parseRating = (value) => {
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
};

const getScoreBand = (score) => {
  if (score >= 8) {
    return {
      label: "Strong",
      pill: "bg-emerald-50 text-emerald-700 border-emerald-200",
      bar: "bg-emerald-500",
    };
  }
  if (score >= 6) {
    return {
      label: "Solid",
      pill: "bg-violet-50 text-violet-700 border-violet-200",
      bar: "bg-violet-600",
    };
  }
  if (score >= 4) {
    return {
      label: "Developing",
      pill: "bg-amber-50 text-amber-800 border-amber-200",
      bar: "bg-amber-500",
    };
  }
  return {
    label: "Needs Practice",
    pill: "bg-rose-50 text-rose-700 border-rose-200",
    bar: "bg-rose-500",
  };
};

const FeedbackPage = () => {
  const { id } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedSessionId = searchParams.get("session");
  const [interview, setInterview] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [allFeedbacks, setAllFeedbacks] = useState([]);
  const [activeFeed, setActiveFeed] = useState("");
  const { userId } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    if (!id) {
      navigate("/interviews", { replace: true });
      return;
    }
    if (!userId) return;

    const loadData = async () => {
      setIsLoading(true);
      try {
        const docRef = doc(db, "mockinterviews", id);
        const docSnap = await getDoc(docRef);
        if (!docSnap.exists()) {
          toast.error("Interview not found.");
          navigate("/interviews", { replace: true });
          return;
        }
        const interviewData = docSnap.data();
        if (interviewData.userId && interviewData.userId !== userId) {
          toast.error("You do not have access to this feedback.");
          navigate("/interviews", { replace: true });
          return;
        }
        setInterview({ id: docSnap.id, ...interviewData });

        const q = query(
          collection(db, "userAnswers"),
          where("userId", "==", userId),
          where("mockIdRef", "==", id)
        );
        const querySnap = await getDocs(q);
        const rows = querySnap.docs.map((d) => ({
          id: d.id,
          ...d.data(),
        }));

        rows.sort((a, b) => {
          const tA = a.createdAt?.toMillis ? a.createdAt.toMillis() : 0;
          const tB = b.createdAt?.toMillis ? b.createdAt.toMillis() : 0;
          return tA - tB;
        });

        setAllFeedbacks(rows);
        const scoped = selectedSessionId
          ? rows.filter((r) => r.sessionId === selectedSessionId)
          : rows;
        const initialList = scoped.length > 0 ? scoped : rows;
        if (initialList.length > 0) {
          setActiveFeed(initialList[0].id);
        }
      } catch (error) {
        console.error("Error loading feedback:", error);
        toast.error("Failed to load feedback. Please try again.");
      } finally {
        setIsLoading(false);
      }
    };

    loadData();
  }, [id, userId, navigate, selectedSessionId]);

  const feedbacks = useMemo(() => {
    if (!selectedSessionId) return allFeedbacks;
    const matched = allFeedbacks.filter((f) => f.sessionId === selectedSessionId);
    return matched.length > 0 ? matched : allFeedbacks;
  }, [allFeedbacks, selectedSessionId]);

  const showingSingleSession = Boolean(
    selectedSessionId && allFeedbacks.some((f) => f.sessionId === selectedSessionId) && feedbacks.length < allFeedbacks.length
  );

  const overallNumeric = useMemo(() => {
    const validRatings = feedbacks
      .map((f) => parseRating(f.rating))
      .filter((r) => r !== null);

    if (validRatings.length === 0) return null;
    const sum = validRatings.reduce((acc, r) => acc + r, 0);
    return sum / validRatings.length;
  }, [feedbacks]);

  const rubricAverages = useMemo(() => {
    const result = [];
    for (const dim of RUBRIC_LABELS) {
      const vals = feedbacks
        .map((f) => parseRating(f.rubricScores?.[dim.key]))
        .filter((v) => v !== null);
      if (vals.length > 0) {
        const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
        result.push({ ...dim, num: avg, avg: avg.toFixed(1) });
      }
    }
    return result;
  }, [feedbacks]);

  if (isLoading) {
    return <LoaderPage className="w-full h-[70vh]" />;
  }

  const overallBand = overallNumeric !== null ? getScoreBand(overallNumeric) : null;
  const techList = (interview?.techStack || "")
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);

  return (
    <div className="w-full max-w-5xl mx-auto px-4 sm:px-6 py-6 md:py-10 space-y-7">
      {/* Top Breadcrumb Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <CustomBreadCrumb
          breadCrumbPage="Assessment Report"
          breadCrumpItems={[
            { label: "Mock Interviews", link: "/interviews" },
            {
              label: interview?.position || "Interview",
              link: `/interview/${interview?.id || id}`,
            },
          ]}
        />

        <Button
          asChild
          variant="outline"
          size="sm"
          className="rounded-lg border-slate-200 text-slate-600 hover:text-slate-900"
        >
          <Link to="/interviews">
            <ArrowLeft className="w-3.5 h-3.5 mr-1.5" />
            All Interviews
          </Link>
        </Button>
      </div>

      {/* Executive Summary Header Card */}
      <div className="rounded-2xl border border-slate-200/90 bg-white p-6 sm:p-8 shadow-sm">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="space-y-3 flex-1 min-w-0">
            <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-violet-600">
              Interview Assessment Report
            </p>
            <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">
              {interview?.position || "Mock Interview Feedback"}
            </h1>
            {interview?.description && (
              <p className="text-sm text-slate-600 leading-relaxed max-w-2xl line-clamp-2">
                {interview.description}
              </p>
            )}
            <div className="flex flex-wrap items-center gap-2 pt-1">
              {interview?.interviewType && (
                <Badge variant="outline" className="rounded-lg capitalize bg-slate-50 text-slate-700 border-slate-200 font-medium">
                  {interview.interviewType}
                </Badge>
              )}
              {interview?.resumeId && (
                <Badge variant="outline" className="rounded-lg bg-violet-50 text-violet-700 border-violet-200 font-medium">
                  Resume-aware
                </Badge>
              )}
              <Badge variant="outline" className="rounded-lg bg-slate-50 text-slate-600 border-slate-200 font-normal">
                {feedbacks.length} {feedbacks.length === 1 ? "response" : "responses"} evaluated
              </Badge>
              {techList.slice(0, 4).map((tech) => (
                <Badge
                  key={tech}
                  variant="outline"
                  className="rounded-lg bg-white text-slate-600 border-slate-200 font-normal"
                >
                  {tech}
                </Badge>
              ))}
            </div>
          </div>

          {/* Restrained Overall Score Display */}
          <div className="shrink-0 flex md:flex-col items-center md:items-end justify-between gap-3 rounded-2xl border border-slate-200/80 bg-slate-50/70 px-6 py-4 min-w-[180px]">
            <div className="space-y-1 md:text-right">
              <p className="text-xs font-medium text-slate-500">Overall Score</p>
              <div className="flex items-baseline md:justify-end gap-1">
                <span className="text-4xl font-bold tracking-tight text-slate-900 tabular-nums">
                  {overallNumeric !== null ? overallNumeric.toFixed(1) : "—"}
                </span>
                <span className="text-sm font-medium text-slate-400">/ 10</span>
              </div>
            </div>
            {overallBand && (
              <Badge variant="outline" className={cn("rounded-full px-3 py-0.5 text-xs font-semibold", overallBand.pill)}>
                {overallBand.label}
              </Badge>
            )}
          </div>
        </div>

        {/* Five Evaluation Dimensions */}
        {rubricAverages.length > 0 && (
          <div className="mt-7 pt-6 border-t border-slate-100 space-y-3">
            <h2 className="text-xs font-semibold uppercase tracking-[0.1em] text-slate-500">
              Performance by Dimension
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
              {rubricAverages.map((dim) => {
                const band = getScoreBand(dim.num);
                const widthPct = Math.max(4, Math.min(100, Math.round((dim.num / 10) * 100)));
                return (
                  <div
                    key={dim.key}
                    className="rounded-xl border border-slate-200/80 bg-slate-50/50 p-3.5 space-y-2.5"
                  >
                    <p className="text-xs font-medium text-slate-600 leading-snug min-h-[2rem] flex items-start">
                      {dim.label}
                    </p>
                    <div className="flex items-baseline justify-between">
                      <span className="text-xl font-bold text-slate-900 tabular-nums">
                        {dim.avg}
                      </span>
                      <span className="text-[11px] text-slate-400 tabular-nums">/ 10</span>
                    </div>
                    <div className="h-1.5 w-full rounded-full bg-slate-200/80 overflow-hidden">
                      <div
                        className={cn("h-full rounded-full transition-all duration-500", band.bar)}
                        style={{ width: `${widthPct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* Question-by-Question Assessment */}
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold tracking-tight text-slate-900">
            Question-by-Question Review
          </h2>
          <div className="flex items-center gap-3">
            {showingSingleSession && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setSearchParams({})}
                className="rounded-lg border-slate-200 text-xs text-slate-600"
              >
                Show All Attempts ({allFeedbacks.length})
              </Button>
            )}
            <span className="text-xs text-slate-500">
              Click any question to expand details
            </span>
          </div>
        </div>

        {feedbacks.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center space-y-2">
            <FileText className="w-8 h-8 text-slate-300 mx-auto" />
            <p className="text-sm font-medium text-slate-700">No evaluated responses yet</p>
            <p className="text-xs text-slate-500">
              Complete a mock interview session to view your full rubric report here.
            </p>
          </div>
        ) : (
          <Accordion
            type="single"
            collapsible
            value={activeFeed}
            onValueChange={setActiveFeed}
            className="space-y-3"
          >
            {feedbacks.map((feed, index) => {
              const score = parseRating(feed.rating);
              const band = score !== null ? getScoreBand(score) : null;
              const hasRubric = Boolean(feed.rubricScores);

              return (
                <AccordionItem
                  key={feed.id}
                  value={feed.id}
                  className="rounded-2xl border border-slate-200/90 bg-white overflow-hidden shadow-xs"
                >
                  <AccordionTrigger className="px-5 sm:px-6 py-4 hover:bg-slate-50/70 hover:no-underline transition-colors data-[state=open]:bg-slate-50/80 data-[state=open]:border-b data-[state=open]:border-slate-100">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 w-full pr-3 text-left">
                      <div className="flex items-start gap-3 min-w-0">
                        <span className="shrink-0 inline-flex h-6 w-6 items-center justify-center rounded-md bg-slate-100 text-[11px] font-semibold text-slate-600 tabular-nums mt-0.5">
                          {index + 1}
                        </span>
                        <div className="space-y-1.5 min-w-0">
                          <p className="text-sm sm:text-[15px] font-medium text-slate-900 leading-snug">
                            {feed.question}
                          </p>
                          <div className="flex flex-wrap items-center gap-1.5">
                            {feed.topic && (
                              <Badge variant="outline" className="rounded-md bg-white text-slate-600 border-slate-200 text-[10px] font-medium">
                                {feed.topic}
                              </Badge>
                            )}
                            {feed.difficulty && (
                              <Badge variant="outline" className="rounded-md capitalize bg-white text-slate-500 border-slate-200 text-[10px] font-normal">
                                {feed.difficulty}
                              </Badge>
                            )}
                            {feed.isFollowUp && (
                              <Badge variant="outline" className="rounded-md bg-amber-50 text-amber-800 border-amber-200 text-[10px] font-medium">
                                <Sparkles className="w-2.5 h-2.5 mr-1" />
                                Follow-up
                              </Badge>
                            )}
                          </div>
                        </div>
                      </div>

                      {score !== null && band && (
                        <Badge
                          variant="outline"
                          className={cn(
                            "shrink-0 self-start sm:self-center rounded-full px-3 py-1 text-xs font-semibold tabular-nums",
                            band.pill
                          )}
                        >
                          {score.toFixed(1)} / 10
                        </Badge>
                      )}
                    </div>
                  </AccordionTrigger>

                  <AccordionContent className="px-5 sm:px-6 py-6 space-y-5">
                    {/* Per-question 5-dimension strip */}
                    {hasRubric && (
                      <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
                        {RUBRIC_LABELS.map((dim) => {
                          const val = parseRating(feed.rubricScores?.[dim.key]);
                          const dimBand = val !== null ? getScoreBand(val) : null;
                          return (
                            <div
                              key={dim.key}
                              className="rounded-xl border border-slate-200/80 bg-slate-50/60 px-3 py-2.5 space-y-1.5"
                            >
                              <p className="text-[11px] font-medium text-slate-500 leading-tight">
                                {dim.label}
                              </p>
                              <p className="text-base font-bold text-slate-900 tabular-nums">
                                {val !== null ? val : "–"}
                                <span className="text-[11px] font-normal text-slate-400"> / 10</span>
                              </p>
                              {dimBand && (
                                <div className="h-1 w-full rounded-full bg-slate-200/80 overflow-hidden">
                                  <div
                                    className={cn("h-full rounded-full", dimBand.bar)}
                                    style={{ width: `${Math.max(4, Math.min(100, val * 10))}%` }}
                                  />
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {/* Evaluation Summary */}
                    <div className="rounded-xl border border-slate-200/80 border-l-4 border-l-violet-500 bg-white p-4 space-y-1.5">
                      <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-violet-700">
                        <Lightbulb className="h-3.5 w-3.5" />
                        Evaluation Summary
                      </div>
                      <p className="text-sm text-slate-700 leading-relaxed">
                        {feed.reasoningSummary || feed.feedback}
                      </p>
                    </div>

                    {/* Strengths & Areas to Improve */}
                    {((Array.isArray(feed.strengths) && feed.strengths.length > 0) ||
                      (Array.isArray(feed.improvements) && feed.improvements.length > 0)) && (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                        {Array.isArray(feed.strengths) && feed.strengths.length > 0 && (
                          <div className="rounded-xl border border-emerald-200/70 bg-emerald-50/50 p-4 space-y-2.5">
                            <h3 className="flex items-center gap-2 text-sm font-semibold text-emerald-900">
                              <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
                              Strengths
                            </h3>
                            <ul className="space-y-1.5 text-sm text-slate-700 leading-relaxed list-disc pl-5 marker:text-emerald-500">
                              {feed.strengths.map((s, i) => (
                                <li key={i}>{s}</li>
                              ))}
                            </ul>
                          </div>
                        )}

                        {Array.isArray(feed.improvements) && feed.improvements.length > 0 && (
                          <div className="rounded-xl border border-amber-200/70 bg-amber-50/50 p-4 space-y-2.5">
                            <h3 className="flex items-center gap-2 text-sm font-semibold text-amber-900">
                              <AlertCircle className="h-4 w-4 text-amber-600 shrink-0" />
                              Areas to Improve
                            </h3>
                            <ul className="space-y-1.5 text-sm text-slate-700 leading-relaxed list-disc pl-5 marker:text-amber-500">
                              {feed.improvements.map((imp, i) => (
                                <li key={i}>{imp}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    )}

                    {/* Your Answer vs Ideal Answer */}
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-4 space-y-2">
                        <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-600">
                          <MessageSquareText className="h-3.5 w-3.5 text-slate-500" />
                          Your Answer
                        </h3>
                        <p className="text-sm text-slate-700 leading-relaxed whitespace-pre-wrap break-words">
                          {feed.user_ans}
                        </p>
                      </div>

                      <div className="rounded-xl border border-violet-200/70 bg-violet-50/40 p-4 space-y-2">
                        <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-violet-700">
                          <BookOpen className="h-3.5 w-3.5 text-violet-600" />
                          Ideal Answer
                        </h3>
                        <p className="text-sm text-slate-700 leading-relaxed whitespace-pre-wrap break-words">
                          {feed.correct_ans}
                        </p>
                      </div>
                    </div>

                    {/* Subtle Reference Topics Footer */}
                    {Array.isArray(feed.retrievedContext) && feed.retrievedContext.length > 0 && (
                      <div className="pt-3 border-t border-slate-100 flex flex-wrap items-center gap-2">
                        <span className="text-[11px] font-medium text-slate-400">
                          Reference topics:
                        </span>
                        {feed.retrievedContext.map((ref, idx) => (
                          <span
                            key={`${ref.id}-${idx}`}
                            className="inline-flex items-center rounded-md bg-slate-100/80 px-2 py-0.5 text-[11px] text-slate-600"
                          >
                            {ref.topic} · {ref.subtopic}
                          </span>
                        ))}
                      </div>
                    )}
                  </AccordionContent>
                </AccordionItem>
              );
            })}
          </Accordion>
        )}
      </div>
    </div>
  );
};

export default FeedbackPage;
