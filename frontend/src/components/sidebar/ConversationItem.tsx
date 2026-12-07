import { useEffect, useRef, useState } from "react";
import { EditIcon, TrashIcon } from "../common/Icons";
import type { Conversation } from "../../types";

export function ConversationItem({
  conversation,
  active,
  onSelect,
  onRename,
  onDelete,
}: {
  conversation: Conversation;
  active: boolean;
  onSelect: () => void;
  onRename: (title: string) => void;
  onDelete: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(conversation.title);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editing) inputRef.current?.select();
  }, [editing]);

  const commit = () => {
    const trimmed = draft.trim();
    if (trimmed && trimmed !== conversation.title) onRename(trimmed);
    else setDraft(conversation.title);
    setEditing(false);
  };

  if (editing) {
    return (
      <li>
        <input
          ref={inputRef}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit();
            if (e.key === "Escape") {
              setDraft(conversation.title);
              setEditing(false);
            }
          }}
          className="w-full rounded-md border border-accent-500 bg-base-800 px-2 py-1.5 text-sm text-slate-100 outline-none"
          aria-label="Conversation title"
        />
      </li>
    );
  }

  return (
    <li>
      <div
        className={`group flex items-center gap-1 rounded-md px-2 py-1.5 text-sm transition-colors ${
          active
            ? "bg-base-700 text-slate-100"
            : "text-slate-300 hover:bg-base-800"
        }`}
      >
        <button
          type="button"
          onClick={onSelect}
          className="min-w-0 flex-1 truncate text-left"
          title={conversation.title}
        >
          {conversation.title}
        </button>
        <div className="flex shrink-0 items-center opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100">
          <button
            type="button"
            onClick={() => setEditing(true)}
            className="rounded p-1 text-slate-400 hover:text-slate-100"
            aria-label={`Rename ${conversation.title}`}
          >
            <EditIcon width={14} height={14} />
          </button>
          <button
            type="button"
            onClick={onDelete}
            className="rounded p-1 text-slate-400 hover:text-offline"
            aria-label={`Delete ${conversation.title}`}
          >
            <TrashIcon width={14} height={14} />
          </button>
        </div>
      </div>
    </li>
  );
}
