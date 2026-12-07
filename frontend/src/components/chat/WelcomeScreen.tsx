import { SparkIcon } from "../common/Icons";

const SUGGESTIONS = [
  "Explain a concept in simple terms",
  "Draft an email or message",
  "Help me plan a project",
  "Write and review some code",
];

export function WelcomeScreen({ onPick }: { onPick: (text: string) => void }) {
  return (
    <div className="flex h-full flex-col items-center justify-center px-6 text-center">
      <div
        className="mb-5 grid h-14 w-14 place-items-center rounded-2xl bg-accent-500/15 text-accent-400"
        aria-hidden="true"
      >
        <SparkIcon width={26} height={26} />
      </div>
      <h1 className="text-2xl font-semibold text-slate-100">Hello.</h1>
      <p className="mt-2 max-w-md text-slate-400">
        How can I assist you today? Ask a question below to get started.
      </p>

      <div className="mt-8 grid w-full max-w-xl grid-cols-1 gap-2 sm:grid-cols-2">
        {SUGGESTIONS.map((s) => (
          <button
            key={s}
            type="button"
            onClick={() => onPick(s)}
            className="rounded-lg border border-base-800 bg-base-900 px-4 py-3 text-left text-sm text-slate-300 transition-colors hover:border-base-700 hover:bg-base-850"
          >
            {s}
          </button>
        ))}
      </div>
    </div>
  );
}
