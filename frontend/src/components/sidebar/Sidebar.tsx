import { useNavigate } from "react-router-dom";
import { PlusIcon, SearchIcon } from "../common/Icons";
import { ConversationItem } from "./ConversationItem";
import { useChatStore } from "../../store/useChatStore";

// Real today: voice + wake word, PC control (apps, volume, media, power), web search,
// screen understanding, reminders, memory, Telegram. Still not built:
const COMING_SOON = ["Browser automation", "Email & calendar", "Routines", "Smart home"];

export function Sidebar({
  isOpen,
  onClose,
}: {
  isOpen: boolean;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const {
    conversations,
    activeId,
    search,
    setSearch,
    selectConversation,
    startNewConversation,
    renameConversation,
    deleteConversation,
  } = useChatStore();

  const handleNew = () => {
    startNewConversation();
    navigate("/");
    onClose();
  };

  const handleSelect = (id: number) => {
    void selectConversation(id);
    navigate("/");
    onClose();
  };

  return (
    <>
      {/* Mobile backdrop */}
      {isOpen && (
        <div
          className="fixed inset-0 z-20 bg-black/50 md:hidden"
          onClick={onClose}
          aria-hidden="true"
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-30 flex w-72 flex-col border-r border-base-800 bg-base-900 transition-transform md:static md:z-0 md:translate-x-0 ${
          isOpen ? "translate-x-0" : "-translate-x-full"
        }`}
        aria-label="Conversations"
      >
        <div className="flex h-14 shrink-0 items-center px-4">
          <span className="text-sm font-semibold tracking-[0.2em] text-slate-100">
            JARVIS
          </span>
        </div>

        <div className="space-y-3 px-3">
          <button
            type="button"
            onClick={handleNew}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent-500 px-3 py-2 text-sm font-medium text-white transition-colors hover:bg-accent-600"
          >
            <PlusIcon width={16} height={16} />
            New chat
          </button>

          <div className="relative">
            <SearchIcon
              width={15}
              height={15}
              className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-500"
            />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search conversations"
              aria-label="Search conversations"
              className="w-full rounded-lg border border-base-700 bg-base-850 py-2 pl-9 pr-3 text-sm text-slate-200 placeholder:text-slate-500 focus:border-accent-500"
            />
          </div>
        </div>

        <nav className="mt-4 min-h-0 flex-1 overflow-y-auto px-3">
          <p className="px-2 pb-1 text-[0.7rem] font-medium uppercase tracking-wider text-slate-500">
            Conversations
          </p>
          {conversations.length === 0 ? (
            <p className="px-2 py-2 text-xs text-slate-500">
              {search ? "No matches." : "No conversations yet."}
            </p>
          ) : (
            <ul className="space-y-0.5">
              {conversations.map((c) => (
                <ConversationItem
                  key={c.id}
                  conversation={c}
                  active={c.id === activeId}
                  onSelect={() => handleSelect(c.id)}
                  onRename={(title) => void renameConversation(c.id, title)}
                  onDelete={() => void deleteConversation(c.id)}
                />
              ))}
            </ul>
          )}

          <p className="px-2 pb-1 pt-5 text-[0.7rem] font-medium uppercase tracking-wider text-slate-500">
            Modules
          </p>
          <ul className="space-y-0.5">
            {COMING_SOON.map((name) => (
              <li
                key={name}
                className="flex items-center justify-between rounded-md px-2 py-1.5 text-sm text-slate-500"
              >
                <span>{name}</span>
                <span className="rounded bg-base-800 px-1.5 py-0.5 text-[0.65rem] uppercase tracking-wide text-slate-500">
                  Soon
                </span>
              </li>
            ))}
          </ul>
        </nav>

        <div className="shrink-0 border-t border-base-800 p-3">
          <button
            type="button"
            onClick={() => {
              navigate("/settings");
              onClose();
            }}
            className="w-full rounded-md px-2 py-2 text-left text-sm text-slate-300 hover:bg-base-800"
          >
            Settings
          </button>
        </div>
      </aside>
    </>
  );
}
