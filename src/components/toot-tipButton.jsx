import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import { Loader } from "lucide-react";

export const TooltipButton = ({
  content,
  icon,
  onClick,
  buttonVariant = "ghost",
  buttonClassName = "",
  delay = 0,
  disabled = false,
  disbaled = false,
  loading = false,
  type = "button",
}) => {
  const isDisabled = disabled || disbaled || loading;
  return (
    <TooltipProvider delayDuration={delay}>
      <Tooltip>
        <TooltipTrigger asChild>
          <span className={isDisabled ? "inline-flex cursor-not-allowed" : "inline-flex cursor-pointer"}>
            <Button
              type={type}
              size="icon"
              disabled={isDisabled}
              variant={buttonVariant}
              className={buttonClassName}
              onClick={onClick}
            >
              {loading ? (
                <Loader className="min-w-4 min-h-4 animate-spin text-emerald-500" />
              ) : (
                icon
              )}
            </Button>
          </span>
        </TooltipTrigger>
        <TooltipContent>
          <p>{loading ? "Loading..." : content}</p>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
};
