import {
  CameraOff,
  Disc3Icon,
  Loader,
  Mic,
  RotateCcw,
  Send,
  Video,
  VideoOff,
} from "lucide-react";
import React, { useEffect, useRef, useState } from "react";
import useSpeechToText from "react-hook-speech-to-text";
import { TooltipButton } from "./toot-tipButton";
import Webcam from "react-webcam";
import { toast } from "sonner";
import { Button } from "./button";
import { Textarea } from "./ui/textarea";

const RecordAnswer = ({
  questionKey,
  isWebCamEnable,
  setIsWebCamEnable,
  onSubmitAnswer,
  isProcessing = false,
  disabled = false,
  submitLabel = "Save Answer & Next",
}) => {
  const {
    error: speechError,
    interimResult,
    isRecording,
    results,
    startSpeechToText,
    stopSpeechToText,
    setResults,
  } = useSpeechToText({
    continuous: true,
    useLegacyResults: false,
  });

  const [userAnswer, setUserAnswer] = useState("");
  const lastTranscriptRef = useRef("");
  const isRecordingRef = useRef(false);
  isRecordingRef.current = isRecording;

  const isSpeechSupported =
    typeof window !== "undefined" &&
    Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);

  // Sync final speech-to-text chunks into the answer box without clobbering manual edits
  useEffect(() => {
    const combined = (results || [])
      .filter((item) => typeof item !== "string" && item?.transcript)
      .map((item) => item.transcript.trim())
      .join(" ")
      .trim();

    if (combined && combined !== lastTranscriptRef.current) {
      const prev = lastTranscriptRef.current;
      lastTranscriptRef.current = combined;
      if (prev && combined.startsWith(prev)) {
        const delta = combined.slice(prev.length).trim();
        if (delta) {
          setUserAnswer((cur) => (cur ? `${cur} ${delta}` : delta));
        }
      } else {
        setUserAnswer(combined);
      }
    }
  }, [results]);

  // Reset input and stop recording whenever the active question changes
  useEffect(() => {
    if (isRecordingRef.current) {
      stopSpeechToText();
    }
    setUserAnswer("");
    lastTranscriptRef.current = "";
    if (typeof setResults === "function") {
      setResults([]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [questionKey]);

  // Surface microphone / permission errors clearly
  useEffect(() => {
    if (speechError) {
      toast.error("Microphone / Speech Error", {
        description: String(speechError),
      });
    }
  }, [speechError]);

  const handleToggleRecording = () => {
    if (isProcessing || disabled) return;
    if (!isSpeechSupported) {
      toast.info("Voice input unavailable in this browser", {
        description: "Please type your answer directly in the text box below.",
      });
      return;
    }
    if (isRecording) {
      stopSpeechToText();
    } else {
      try {
        startSpeechToText();
      } catch (err) {
        toast.error("Could not start microphone", {
          description: err?.message || "Please check microphone permissions or type your answer.",
        });
      }
    }
  };

  const handleClearAndRestart = () => {
    if (isProcessing || disabled) return;
    if (isRecording) {
      stopSpeechToText();
    }
    setUserAnswer("");
    lastTranscriptRef.current = "";
    if (typeof setResults === "function") {
      setResults([]);
    }
    toast.info("Answer cleared");
  };

  const handleSubmit = async () => {
    if (isProcessing || disabled) return;
    if (isRecording) {
      stopSpeechToText();
    }

    const combined = `${userAnswer} ${interimResult || ""}`.trim();
    if (combined.length < 15) {
      toast.error("Answer is too short", {
        description: "Please provide at least 15 characters before submitting.",
      });
      return;
    }

    const ok = await onSubmitAnswer(combined);
    if (ok) {
      setUserAnswer("");
      lastTranscriptRef.current = "";
      if (typeof setResults === "function") {
        setResults([]);
      }
    }
  };

  const currentLength = `${userAnswer} ${interimResult || ""}`.trim().length;
  const wordCount = userAnswer.trim() ? userAnswer.trim().split(/\s+/).length : 0;

  return (
    <div className="w-full grid grid-cols-1 lg:grid-cols-[248px_1fr] gap-5 items-start">
      {/* Left rail: Compact optional webcam preview + unified voice controls */}
      <div className="flex flex-col gap-3">
        <div className="relative w-full aspect-[4/3] bg-slate-50 border border-slate-200/90 shadow-xs rounded-2xl flex items-center justify-center overflow-hidden">
          {isWebCamEnable ? (
            <Webcam
              onUserMedia={() => setIsWebCamEnable(true)}
              onUserMediaError={() => {
                setIsWebCamEnable(false);
                toast.error("Webcam access denied. Continuing without video preview.");
              }}
              className="w-full h-full object-cover"
            />
          ) : (
            <div className="flex flex-col items-center justify-center text-center px-4">
              <div className="h-11 w-11 rounded-full bg-slate-100 border border-slate-200/80 flex items-center justify-center mb-2.5">
                <CameraOff className="w-5 h-5 text-slate-400" />
              </div>
              <p className="text-xs font-medium text-slate-600">Preview off</p>
              <p className="text-[11px] text-slate-400 mt-0.5 leading-snug">
                Local only · not recorded
              </p>
            </div>
          )}
        </div>

        {/* Unified control bar */}
        <div className="flex items-center justify-between gap-2 rounded-xl border border-slate-200/90 bg-white px-2.5 py-2 shadow-xs">
          <div className="flex items-center gap-1.5">
            <TooltipButton
              content={isWebCamEnable ? "Turn Off Preview" : "Turn On Preview"}
              buttonVariant="ghost"
              buttonClassName={
                isWebCamEnable
                  ? "h-9 w-9 rounded-lg bg-slate-100 text-slate-800 hover:bg-slate-200"
                  : "h-9 w-9 rounded-lg text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              }
              icon={
                isWebCamEnable ? (
                  <VideoOff className="w-4 h-4" />
                ) : (
                  <Video className="w-4 h-4" />
                )
              }
              onClick={() => setIsWebCamEnable(!isWebCamEnable)}
            />

            <TooltipButton
              content={
                !isSpeechSupported
                  ? "Speech recognition unavailable (use text box)"
                  : isRecording
                    ? "Stop Recording"
                    : "Record Answer"
              }
              disabled={isProcessing || disabled}
              buttonVariant="ghost"
              buttonClassName={
                isRecording
                  ? "h-9 w-9 rounded-lg bg-violet-600 text-white hover:bg-violet-700 ring-4 ring-violet-100"
                  : "h-9 w-9 rounded-lg bg-violet-50 text-violet-700 hover:bg-violet-100"
              }
              icon={
                isRecording ? (
                  <Disc3Icon className="w-4 h-4 animate-spin" />
                ) : (
                  <Mic className="w-4 h-4" />
                )
              }
              onClick={handleToggleRecording}
            />
          </div>

          <TooltipButton
            content="Clear Answer"
            disabled={isProcessing || disabled || (!userAnswer && !isRecording)}
            buttonVariant="ghost"
            buttonClassName="h-9 w-9 rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-800"
            icon={<RotateCcw className="w-4 h-4" />}
            onClick={handleClearAndRestart}
          />
        </div>

        {/* Concise status hint */}
        <div className="px-1 text-[11px] leading-snug">
          {isRecording ? (
            <span className="inline-flex items-center gap-1.5 font-medium text-violet-700">
              <span className="h-2 w-2 rounded-full bg-violet-600 animate-pulse" />
              Listening... click mic to stop
            </span>
          ) : !isSpeechSupported ? (
            <span className="text-amber-700">
              Voice input unavailable here — type your answer.
            </span>
          ) : speechError ? (
            <span className="text-rose-600">
              Mic error: {String(speechError)}
            </span>
          ) : (
            <span className="text-slate-500">
              Use the microphone to dictate or type your response.
            </span>
          )}
        </div>
      </div>

      {/* Right panel: Focused answer composer */}
      <div className="w-full rounded-2xl border border-slate-200/90 bg-white p-5 sm:p-6 shadow-xs space-y-3">
        <div className="flex items-center justify-between gap-2">
          <label
            htmlFor={`answer-box-${questionKey}`}
            className="text-sm font-semibold text-slate-800"
          >
            Your Answer
          </label>
          <span className="text-xs tabular-nums text-slate-400">
            {wordCount} {wordCount === 1 ? "word" : "words"} · {userAnswer.trim().length} chars
          </span>
        </div>

        <Textarea
          id={`answer-box-${questionKey}`}
          value={userAnswer}
          onChange={(e) => setUserAnswer(e.target.value)}
          disabled={isProcessing || disabled}
          rows={7}
          placeholder="Explain your approach, trade-offs, and reasoning clearly. Speak with the microphone or type here..."
          className="min-h-[168px] rounded-xl border-slate-200 bg-slate-50/40 text-sm sm:text-[15px] leading-relaxed text-slate-900 placeholder:text-slate-400 focus-visible:border-violet-400 focus-visible:ring-violet-200 resize-y"
        />

        {interimResult && (
          <div className="rounded-lg bg-violet-50/70 border border-violet-100 px-3 py-2 text-xs text-violet-900">
            <span className="font-semibold">Live transcript:</span> {interimResult}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100">
          <span className="text-xs text-slate-400">
            {currentLength < 15
              ? `Add at least ${15 - currentLength} more characters to continue`
              : "Ready to submit"}
          </span>

          <Button
            type="button"
            onClick={handleSubmit}
            disabled={isProcessing || disabled || currentLength < 15}
            className="h-10 rounded-xl bg-violet-600 px-5 text-sm font-medium text-white shadow-xs hover:bg-violet-700 disabled:opacity-50"
          >
            {isProcessing ? (
              <>
                <Loader className="w-4 h-4 mr-2 animate-spin" />
                Saving &amp; Preparing Next...
              </>
            ) : (
              <>
                <Send className="w-4 h-4 mr-2" />
                {submitLabel}
              </>
            )}
          </Button>
        </div>
      </div>
    </div>
  );
};

export default RecordAnswer;
