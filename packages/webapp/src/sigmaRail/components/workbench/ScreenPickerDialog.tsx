import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ConfirmDialog } from '@sb/webapp-core/components/confirmDialog';
import { Button } from '@sb/webapp-core/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@sb/webapp-core/components/ui/dialog';
import { Input } from '@sb/webapp-core/components/ui/input';
import { deleteSavedScreen, type UnlistedScreen } from '../../api/screens';
import { PanelState } from '../PanelState';
import type { SavedScreen, ScreenTemplateSummary } from '../../types';
import { formatDate } from "../../lib/format";

interface ScreenPickerDialogProps {
  isOpen: boolean;
  onClose: () => void;
  templates: ScreenTemplateSummary[];
  templatesLoading?: boolean;
  templatesError?: string | null;
  screens: SavedScreen[];
  /** The person's stored screens that can't be listed (ADR 0113 rule 5), named once (#1142). */
  unlisted?: UnlistedScreen[];
  /** Whose browser memory of the notice this is. */
  userId?: string | null;
  screensLoading?: boolean;
  screensError?: string | null;
  screensWarning?: string | null;
  onRetryLoad?: () => void;
  /** Asks for the built-in screens again after they failed to load. */
  onRetryTemplates?: () => void;
  onSelectTemplate: (templateId: string) => void;
  onSelectScreen: (screen: SavedScreen) => void;
}

type FilterCategory = 'all' | 'system' | 'custom';

export function ScreenPickerDialog({
  isOpen,
  onClose,
  templates,
  templatesLoading = false,
  templatesError = null,
  screens,
  unlisted = [],
  userId = null,
  screensLoading = false,
  screensError = null,
  screensWarning = null,
  onRetryLoad,
  onRetryTemplates,
  onSelectTemplate,
  onSelectScreen,
}: ScreenPickerDialogProps) {
  const [filter, setFilter] = useState<FilterCategory>('all');
  const [search, setSearch] = useState('');
  const seenKey = unlistedSeenKey(userId);
  const unlistedNames = JSON.stringify(unlisted.map((screen) => screen.name).sort());
  const [seen, setSeen] = useState<string | null>(() => readSeen(seenKey));
  const [notice, setNotice] = useState<boolean | null>(null);
  // Shown until Got it, and again whenever the list of unlisted screens changes (#1142).
  const noticeOpen = unlisted.length > 0 && (notice ?? seen !== unlistedNames);
  const gotIt = () => {
    writeSeen(seenKey, unlistedNames);
    setSeen(unlistedNames);
    setNotice(false);
  };
  const queryClient = useQueryClient();

  const deleteMutation = useMutation({
    mutationFn: (id: string | number) => deleteSavedScreen(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['saved-screens'] });
      queryClient.invalidateQueries({ queryKey: ['saved-screens-dialog'] });
    },
  });

  const templateIds = new Set(templates.map((template) => template.id));
  const legacySystemScreens = screens.filter(
    (screen) => screen.is_system && !templateIds.has(String(screen.id)),
  );
  const savedScreens = screens.filter((screen) => !screen.is_system);
  const displayedTemplates = templates.filter((template) => {
    if (filter === 'custom') return false;
    if (!search.trim()) return true;
    const query = search.toLowerCase();
    return (
      template.label.toLowerCase().includes(query) ||
      template.id.toLowerCase().includes(query) ||
      (template.description && template.description.toLowerCase().includes(query))
    );
  });
  const displayedScreens = savedScreens.filter((screen) => {
    if (filter === 'system') return false;
    if (!search.trim()) return true;
    const query = search.toLowerCase();
    return (
      screen.name.toLowerCase().includes(query) ||
      (screen.description &&
        screen.description.toLowerCase().includes(query)) ||
      String(screen.id).toLowerCase().includes(query)
    );
  });
  const displayedSystemScreens = legacySystemScreens.filter((screen) => {
    if (filter === 'custom') return false;
    if (!search.trim()) return true;
    const query = search.toLowerCase();
    return (
      screen.name.toLowerCase().includes(query) ||
      (screen.description && screen.description.toLowerCase().includes(query)) ||
      String(screen.id).toLowerCase().includes(query)
    );
  });

  function selectScreen(screen: SavedScreen) {
    onSelectScreen(screen);
    onClose();
  }

  function selectTemplate(template: ScreenTemplateSummary) {
    onSelectTemplate(template.id);
    onClose();
  }

  const resultCount =
    displayedTemplates.length + displayedSystemScreens.length + displayedScreens.length;

  return (
    <Dialog open={isOpen} onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        size="md"
        className="flex h-[min(42rem,calc(100dvh-2rem))] max-h-[calc(100dvh-2rem)] flex-col gap-0 overflow-hidden p-0"
      >
        <DialogHeader className="shrink-0 border-b border-border px-4 py-3 pr-12">
          <DialogTitle className="text-base">Load universe screen</DialogTitle>
          <DialogDescription className="sr-only">
            Choose a system screen or one of your saved screens.{' '}
            {templates.length + legacySystemScreens.length + savedScreens.length} available.
          </DialogDescription>
        </DialogHeader>

        <div className="shrink-0 flex flex-wrap items-center justify-between gap-2 border-b border-border bg-muted/30 px-4 py-2">
          <div
            className="inline-flex min-w-0 flex-wrap rounded-md border border-border bg-background p-0.5"
            aria-label="Filter screens"
          >
            {(
              [
                [
                  'all',
                  `All (${templates.length + legacySystemScreens.length + savedScreens.length})`,
                ],
                [
                  'system',
                  `System (${templates.length + legacySystemScreens.length})`,
                ],
                ['custom', `Saved (${savedScreens.length})`],
              ] as const
            ).map(([category, label]) => (
              <span key={category} className="inline-flex items-center">
              <Button
                key={category}
                type="button"
                variant={filter === category ? 'secondary' : 'ghost'}
                size="sm"
                className="h-8 px-2.5 text-xs"
                aria-pressed={filter === category}
                onClick={() => setFilter(category)}
              >
                {label}
              </Button>
              {category === 'custom' && unlisted.length > 0 && !noticeOpen ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-8 w-8 px-0 text-xs"
                  aria-label="Saved screens that can't be opened here"
                  title="Saved screens that can't be opened here"
                  onClick={() => setNotice(true)}
                >
                  ?
                </Button>
              ) : null}
              </span>
            ))}
          </div>

          <Input
            type="search"
            placeholder="Search screens…"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            className="h-9 w-full text-sm sm:w-48"
            aria-label="Search screens"
          />
        </div>

        <div className="min-h-0 flex-1 divide-y divide-border overflow-y-auto overscroll-y-contain [webkit-overflow-scrolling:touch]">
          {templatesError && filter !== 'custom' && (
            <div className="border-b border-line px-4 py-3">
              <PanelState
                size="inline"
                testId="picker-templates-error"
                status={{ kind: 'failed', what: 'the built-in screens', error: templatesError, onRetry: () => onRetryTemplates?.() }}
              />
            </div>
          )}
          {screensError && filter !== 'system' && (
            <div className="border-b border-line px-4 py-3">
              <PanelState
                size="inline"
                testId="picker-screens-error"
                status={{ kind: 'failed', what: 'your saved screens', error: screensError, onRetry: () => onRetryLoad?.() }}
              />
            </div>
          )}
          {noticeOpen && filter !== 'system' ? <UnlistedNotice unlisted={unlisted} onGotIt={gotIt} /> : null}
          {screensWarning && filter === 'all' && !screensError && (
            <div
              role="status"
              className="border-b border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground"
            >
              {screensWarning}
            </div>
          )}
          {resultCount === 0 && (screensLoading || templatesLoading) ? (
            <PanelState size="row" testId="picker-loading" status={{ kind: 'loading', what: 'the screen catalog' }} />
          ) : resultCount === 0 &&
            (screensError || screensWarning || templatesError) ? null : resultCount === 0 ? (
            <PanelState
              size="row"
              testId="picker-empty"
              status={{
                kind: 'empty',
                text: search.trim()
                  ? 'No screens match your search.'
                  : filter === 'custom'
                    ? 'You have no saved screens yet. Save a screen from the Screener and it will appear here.'
                    : filter === 'system'
                      ? 'No built-in screens are available.'
                      : 'No screens are available yet.',
              }}
            />
          ) : (
            <>
              {displayedTemplates.map((template) => (
                <div
                  key={`template:${template.id}`}
                  className="group flex items-center gap-2 px-4 py-3 transition-colors hover:bg-muted/40"
                >
                  <Button
                    type="button"
                    variant="ghost"
                    className="h-auto min-w-0 flex-1 flex-col items-start justify-center gap-1 whitespace-normal px-0 py-1 text-left"
                    onClick={() => selectTemplate(template)}
                    aria-label={`Load template ${template.label}`}
                  >
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-foreground">{template.label}</span>
                      <span className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[10px] font-medium text-muted-foreground">
                        System template
                      </span>
                    </span>
                    {template.description && (
                      <span className="text-xs font-normal leading-snug text-muted-foreground">
                        {template.description}
                      </span>
                    )}
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => selectTemplate(template)}
                  >
                    Load
                  </Button>
                </div>
              ))}
              {[...displayedSystemScreens, ...displayedScreens].map((screen) => (
              <div
                key={String(screen.id)}
                className="group flex items-center gap-2 px-4 py-3 transition-colors hover:bg-muted/40"
              >
                <Button
                  type="button"
                  variant="ghost"
                  className="h-auto min-w-0 flex-1 flex-col items-start justify-center gap-1 whitespace-normal px-0 py-1 text-left"
                  onClick={() => selectScreen(screen)}
                >
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-foreground">
                      {screen.name}
                    </span>
                    <span className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[10px] font-medium text-muted-foreground">
                      {screen.is_system
                        ? 'System'
                        : screen.is_shared
                          ? 'Shared'
                          : 'My library'}
                    </span>
                  </span>
                  {screen.description ? (
                    <span className="text-xs font-normal leading-snug text-muted-foreground">
                      {screen.description}
                    </span>
                  ) : screen.created_at ? (
                    <span className="text-xs font-normal text-muted-foreground">
                      Saved {formatDate(screen.created_at)}
                    </span>
                  ) : null}
                </Button>

                <div className="flex shrink-0 items-center gap-1.5">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => selectScreen(screen)}
                  >
                    Load
                  </Button>
                  {!screen.is_system && !screen.is_shared && (
                    <ConfirmDialog
                      onContinue={() => deleteMutation.mutate(screen.id)}
                      variant="destructive"
                      title="Delete saved screen?"
                      description={`“${screen.name}” will be permanently deleted.`}
                      continueLabel="Delete screen"
                    >
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        disabled={deleteMutation.isPending}
                        className="h-9 w-9 text-muted-foreground hover:text-destructive sm:opacity-0 sm:group-hover:opacity-100 sm:focus-visible:opacity-100"
                        aria-label={`Delete screen ${screen.name}`}
                        title="Delete screen"
                      >
                        <span aria-hidden="true">×</span>
                      </Button>
                    </ConfirmDialog>
                  )}
                </div>
              </div>
              ))}
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Said for a stored screen whose conversion has no sentence of its own (#1142 words). */
export const NOT_MOVED_YET =
  "It hasn't been moved to the new query format yet. It will be listed again once it is moved, with the same conditions, sort and limit.";

/** The person's saved screens that aren't listed, each with why, until Got it (#1142). */
function UnlistedNotice({ unlisted, onGotIt }: { unlisted: UnlistedScreen[]; onGotIt: () => void }) {
  return (
    <div role="status" data-testid="unlisted-screens" className="border-b border-border bg-warn-soft/40 px-4 py-3 text-sm text-ink">
      <p className="font-semibold">Some saved screens can&rsquo;t be opened here.</p>
      <ul className="mt-2 max-h-40 space-y-1 overflow-y-auto text-xs">
        {unlisted.map((screen) => (
          <li key={`${screen.id}:${screen.name}`}>
            <span className="font-semibold">{screen.name}</span>: {screen.reason ?? NOT_MOVED_YET}
          </li>
        ))}
      </ul>
      <Button type="button" variant="outline" size="sm" className="mt-2 h-9 px-3 text-xs" onClick={onGotIt}>
        Got it
      </Button>
    </div>
  );
}

const unlistedSeenKey = (userId: string | null) => `sigmarail.unlisted-screens-seen.${userId ?? 'anonymous'}`;

function readSeen(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeSeen(key: string, names: string) {
  try {
    window.localStorage.setItem(key, names);
  } catch {
    // A browser that keeps nothing shows the notice each time.
  }
}
