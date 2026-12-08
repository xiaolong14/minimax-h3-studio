import { MessageCircleQuestion } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@infinite-canvas/plugin-sdk/ui/popover";
import { cn } from "@infinite-canvas/plugin-sdk/ui/utils";

type FeedbackLinkProps = {
    className?: string;
    style?: React.CSSProperties;
};

/**
 * 状态栏问题反馈入口：点击直接展示反馈微信，不再跳转 GitHub。
 */
export function FeedbackLink({ className, style }: FeedbackLinkProps) {
    return (
        <Popover>
            <PopoverTrigger asChild>
                <button
                    type="button"
                    className={cn("inline-flex size-9 shrink-0 cursor-pointer items-center justify-center rounded-full text-stone-600 transition hover:bg-stone-100 hover:text-stone-950 dark:text-stone-300 dark:hover:bg-stone-800 dark:hover:text-white", className)}
                    style={style}
                    aria-label="问题反馈"
                    title="问题反馈"
                >
                    <MessageCircleQuestion aria-hidden className="size-4" />
                </button>
            </PopoverTrigger>
            <PopoverContent align="end" className="w-auto max-w-[calc(100vw-16px)] px-3 py-2">
                <p className="m-0 select-all whitespace-nowrap text-sm">问题反馈：wx: lw26math</p>
            </PopoverContent>
        </Popover>
    );
}
