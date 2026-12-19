# Loading and busy states

The rule: the page is never blank while an answer is on the way, and a control that started something shows it.
The parts live in `web/src/design/primitives/`; the screens only return a promise or change what an area reads.

## Which one to use

| Case | What to show |
|---|---|
| Before the app's script has arrived | The boot placeholder in `web/index.html` |
| A first read: there is nothing to show yet | A loading part (`Skeleton`) in the shape of the content |
| A read again: the old data is on the page | Keep the data and show "Updating" (`UpdatingMark`) |
| An action the person started | The control itself, busy |
| Work with a known share done (run, download, install) | `ProgressBar` with its figure |

## Loading parts

All are `Skeleton` (`loading.tsx`) with a `shape`, a `label` that names what loads, and `rows`. The shapes are
`rows`, `table`, `grouped`, `figures`, `cards`, `detail`, `chart`, `text`, `code` and `chat`. Light and dark use the
same parts, and the light that passes over the bars stops under reduced motion. A screen reader hears "Loading" once,
politely, for the first part of a load; the other parts have a name and stay quiet. After 10 s a part may add
"Still working..." (`slow`). On the phone and the tablet, `rows` and `table` draw as `grouped`.

## Boot placeholder

`web/index.html` draws the shell with its own styles and no request, follows the kept theme, and says "Loading" to a
screen reader. The app replaces it when it renders. If the script fails, it says "The app did not load" with Reload;
after 15 s it adds "Still loading".

## Reading again

`useResource` (`web/src/screens/shared/resource.ts`) keeps the data on a refresh or a filter change and marks it
`stale`. While that read is out, `UpdatingMark` shows a small "Updating" pill at the top, after 250 ms, so a quick
answer shows nothing. Timed re-reads (`refreshMs`) are quiet. An area that is read again keeps its slow and error
messages and Retry.

## Busy controls

One `Spinner` (`spinner.tsx`: a ring in the colour of its place, sizes `sm` and `md`) and one busy store (`busy.ts`,
`useBusy`) serve every control. A press that changes something keeps its control busy until the answer arrives: the
control shows the spinner where its icon or arrow was, sets `aria-busy`, and takes no second press (`aria-disabled`
and the press ignored, so the focus stays where it is). Only the pressed control is busy: a press on another control,
or on another part of the same one (another tab, another option), is never held back and takes the place of the
first.

What frees the control:

- the handler returns a promise: when it settles, kept or failed;
- the handler returns nothing and the press made an area read again within 300 ms (`useResource` counts its first
  load, a retry and a refresh somebody asked for with `startReading`): when those reads are answered, or after 10 s
  at the latest (the area then says it is slow, with Retry);
- the handler returns nothing and starts no read: at once. A control that changes the screen at once is never busy.

| Control | While it waits |
|---|---|
| `Button` | a spinner in place of its icon (before the label when it has none); width kept; words stay |
| `Tabs`, `SectionTabs` | the pressed tab shows a ring before its name; another tab goes through at once and takes its place |
| `PeriodPicker` | a spinner in place of the clock; the button, the quick ranges and Apply take no press |
| `Select`, `Segmented` | a spinner in place of the arrow (the choice made is ringed in a `Segmented`); the same choice takes no second press, another one goes through |
| `Menu`, `RowMenu` | a spinner on the trigger; a picked item may show its own (`MenuItem.busy`) |
| `Switch`, `Checkbox`, `RowSwitch` | a ring on the thumb or beside the box; no second press |

`Button` takes `kind` for the words: `read` says "Loading", `write` says "Saving...", `long` (the default) says
"Working…". `Switch`, `Checkbox` and `RowSwitch` are writes. `Button`, `Select`, `Tabs` and the menus also take
`busy` (or `pending` for tabs) to be drawn busy by their screen.

### The one live region

`UpdatingMark` holds the one live region of the app: the pill's "Updating" and the words of a control that waits are
read out from there, once, politely. Every page draws one; when two are drawn (a page and the dock) the first one
speaks.

### Still working

A press that still waits after `SLOW_PRESS_MS` (2 s, `busy.ts`) is in its second stage: the live region says
"Still working..." and the control carries the same words as its `title`. Both go with the answer. The area keeps its
own slow message at `SLOW_AFTER_MS` (10 s, `web/src/screens/shared/state.ts`).

## Dialogs

`Dialog` (`feedback.tsx`) is a layer (`layers.ts`):

- It takes the focus when it opens and gives it back to what opened it. Tab and Shift+Tab stay inside it.
- Escape closes it, and only the top layer: a select open inside a dialog closes first.
- A press on the dimmed page behind it closes it. A press that starts in the box and ends behind it (a text
  selection) does not.
- Once something was typed or changed in it, a press behind it no longer closes it and the dialog says "Your changes
  are not saved. Use Close or press Escape to discard them." Escape and Close still close it, on purpose.
- While an action it asked for is on its way (`dismissible` false), Close is off and neither Escape nor a press behind
  it closes it; it says "It stays open until the action is done."
- With `onCommit`, Ctrl+Enter (Cmd+Enter) from inside it runs the main action. A plain Enter does not.
