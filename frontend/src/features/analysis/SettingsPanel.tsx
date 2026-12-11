import { Settings2, Sparkles } from "lucide-react";
import type { AnalysisSettings } from "../../store";
import { Tooltip } from "../../components/Tooltip";

const CASE_STYLES = [
  "snake_case",
  "camelCase",
  "kebab-case",
  "pascal_case",
  "lowercase",
  "title_case",
  "original",
];

const LANGUAGES = [
  { value: "en", label: "English" },
  { value: "ar", label: "Arabic" },
  { value: "fr", label: "French" },
  { value: "es", label: "Spanish" },
  { value: "de", label: "German" },
  { value: "ja", label: "Japanese" },
  { value: "zh", label: "Chinese" },
  { value: "auto", label: "Auto-detect" },
];

export interface ProfileOption {
  value: string;
  label: string;
}

export interface SettingsPanelProps {
  settings: AnalysisSettings;
  onPatch: (patch: Partial<AnalysisSettings>) => void;
  profiles: ProfileOption[];
  activeProfile: string;
  onProfileChange: (profile: string) => void;
  autoRoute: boolean;
  showOptions: boolean;
  onToggleOptions: () => void;
  showAdvanced: boolean;
  onToggleAdvanced: () => void;
}

/** Step 2 of the Analysis wizard: profile, language and naming options. */
export function SettingsPanel({
  settings,
  onPatch,
  profiles,
  activeProfile,
  onProfileChange,
  autoRoute,
  showOptions,
  onToggleOptions,
  showAdvanced,
  onToggleAdvanced,
}: SettingsPanelProps) {
  return (
    <div className="ui-surface">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-medium">
          <Sparkles size={16} className="text-accent" />
          2 · Options
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-full border border-border bg-bg px-2.5 py-1 text-[11px] text-text-dim">
            Profile: {activeProfile || "default"}
          </span>
          {autoRoute && (
            <Tooltip
              label="Documents, spreadsheets and audio are analysed with their own profiles automatically."
              side="bottom"
            >
              <span className="rounded-full border border-accent/30 bg-accent/10 px-2.5 py-1 text-[11px] font-semibold text-accent">
                Auto-routed by type
              </span>
            </Tooltip>
          )}
          <button
            type="button"
            className="ui-btn ui-btn-secondary"
            aria-expanded={showOptions}
            onClick={onToggleOptions}
          >
            <Settings2 size={14} />
            {showOptions ? "Hide options" : "More options"}
          </button>
        </div>
      </div>

      {showOptions && (
        <div className="mt-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="analysis-profile" className="mb-1 block text-xs font-medium text-text-dim">
                AI profile
              </label>
              <select
                id="analysis-profile"
                className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
                value={activeProfile}
                onChange={(e) => onProfileChange(e.target.value)}
              >
                {profiles.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="analysis-language" className="mb-1 block text-xs font-medium text-text-dim">
                Language
              </label>
              <select
                id="analysis-language"
                className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
                value={settings.language}
                onChange={(e) => onPatch({ language: e.target.value })}
              >
                {LANGUAGES.map((l) => (
                  <option key={l.value} value={l.value}>
                    {l.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <button
            className="mt-3 flex items-center gap-1.5 text-xs text-accent hover:underline"
            onClick={onToggleAdvanced}
          >
            <Settings2 size={14} />
            {showAdvanced ? "Hide advanced settings" : "Show advanced settings"}
          </button>

          {showAdvanced && (
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="analysis-case-style" className="mb-1 block text-xs font-medium text-text-dim">
                  Case style
                </label>
                <select
                  id="analysis-case-style"
                  className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
                  value={settings.case_style}
                  onChange={(e) => onPatch({ case_style: e.target.value })}
                >
                  {CASE_STYLES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="analysis-max-chars" className="mb-1 block text-xs font-medium text-text-dim">
                  Max filename chars (0 = no limit)
                </label>
                <input
                  id="analysis-max-chars"
                  type="number"
                  min={0}
                  className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
                  value={settings.max_chars}
                  onChange={(e) =>
                    onPatch({ max_chars: Math.max(0, Number(e.target.value) || 0) })
                  }
                />
              </div>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={settings.sort_folders}
                  onChange={(e) => onPatch({ sort_folders: e.target.checked })}
                />
                Sort into category folders
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={settings.skip_rename}
                  onChange={(e) => onPatch({ skip_rename: e.target.checked })}
                />
                Skip rename (metadata only)
              </label>
              <label className="flex items-center gap-2 text-sm sm:col-span-2">
                <input
                  type="checkbox"
                  checked={settings.skip_metadata}
                  onChange={(e) => onPatch({ skip_metadata: e.target.checked })}
                />
                Skip metadata writing
              </label>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
