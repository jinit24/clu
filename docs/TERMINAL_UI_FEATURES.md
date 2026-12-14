# Terminal UI: feature list and roadmap

Clu's readable terminal display is now the default for `python -m clu.run`. Use
`--display plain` when you need the legacy JSON payload for scripts or piping;
`--display terminal --expand` prints full context and tool output.

## Available now

- Configurable `--verbosity quiet|normal|verbose` (normal is the default):
  normal keeps the transcript to progress, tool starts, meaningful output,
  errors, and the answer; quiet keeps only the answer; verbose includes extra
  reasoning/status and periodic live-output counters.
- `--expand` reveals full context and tool output for diagnostics.
- Readable Markdown prose, aligned Markdown tables, and labeled Mermaid source
  diagrams; Git diffs receive colored additions/deletions when the terminal supports it.
- Interactive steer prompt and session continuation instructions.
- Automatic color suppression for non-TTY output, with a JSON mode for automation.

## Feature roadmap

1. **Make runs scannable:** consistent sections (Task, Plan/Activity, Tool,
   Result, Usage), timestamps/durations, persistent status and clearer errors.
2. **Render data well:** robust terminal tables with width-aware wrapping;
   Markdown headings, lists, links and code blocks; selectable Unicode/ASCII
   graph glyphs with labels and small-data charts.
3. **Images and richer charts:** image references currently receive safe text
   fallbacks; binary content is never written to the terminal. Inline image
   support with protocol negotiation, local-file validation, and size limits is
   planned. Richer numeric charting is also planned; current graph rendering
   targets Mermaid flowcharts.
4. **Navigation:** copyable command/session links, optional paging of long
   output, and clear keyboard help without interfering with stdin steering.
5. **Accessibility and portability:** respect `NO_COLOR`, terminal width,
   Unicode capability and non-interactive/piped output; test color, plain,
   narrow-terminal and unsupported-image fallbacks.
6. **Structured event stream:** keep presentation separate from agent behavior;
   add stable events suitable for alternate TUI/frontends and machine consumers.

Mermaid flowcharts render as labeled text edges, not as plotted/native graph
layouts. Tables currently cover Markdown pipe tables only. Graphviz, arbitrary
chart data, full Markdown link styling, keyboard navigation/paging, and a
structured frontend event API remain roadmap work rather than implemented
features.

## Refreshed UX contract

The terminal renderer is a persistent, copyable transcript (not a full-screen
TUI), so it behaves predictably in terminals, scrollback, and logs. Normal mode
keeps progress and tool starts concise, shows meaningful structured results and
errors, and omits routine model reasoning and arbitrary command output. Quiet
mode prints just the answer; verbose mode exposes diagnostic status and
periodic output counters. `--expand` reveals full context and tool results.
Interactive replies are visually separated by `turn answer`, with explicitly
cumulative `session to date` metrics. Cost is shown only when reported; absent
cost is `cost n/a`, never a false $0. Token count details are not
double-counted.

Markdown headings/lists/code, pipe tables, diffs, and straightforward Mermaid
flowchart edges are rendered as readable text, preserving a fallback for
unsupported Mermaid. Image paths and attachments show a safe text fallback;
inline Kitty/iTerm2 protocols remain a roadmap item, so no image bytes are
currently sent to a terminal. Terminal width, `NO_COLOR`, non-TTY output, and
ASCII-only encodings are handled. Use `--display plain` for JSON automation.
