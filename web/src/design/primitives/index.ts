// The design system. Screens use these and nothing else: no HTML element, className or style.
// Each one has props that a React Native version can take as they are.
export { ActionBar, type ActionBarProps } from "./actionbar";
export { AgentCard, type AgentCardProps } from "./agentcard";
export { AgentListCard, type AgentListCardProps } from "./agentlistcard";
export { AgentMessage, type AgentMessageProps, type AgentMessageStatus } from "./agentmessage";
export { AlertBell, badgeCount, bellName, type AlertBellProps, type AlertSeverityName } from "./alertbell";
export { RowIcon, ThemeArt, TileChoice, type TileChoiceProps, type TileOption } from "./appsettings";
export { AppShell, ListDetail, type AppShellProps, type BadgeTone, type Destination, type ListDetailProps } from "./appshell";
export { AttachTile, type AttachTileProps, type TileKind } from "./attachtile";
export { Avatar, AVATAR_TINTS, initialsOf, tintOf, type AvatarProps, type AvatarSize, type AvatarStatus } from "./avatar";
export { ART_STYLE_NAMES, ArtMark, PictureMock, artTint } from "./avatarart";
export { AvatarCrop, type AvatarCropProps } from "./avatarcrop";
export { base64Of } from "./avatarimage";
export { AvatarPicker, type AvatarPickerProps, type AvatarValue } from "./avatarpicker";
export { BlockTable, type BlockColumn, type BlockRow, type BlockTableProps } from "./blocktable";
export { BUSY_SLOW_WORDS, BUSY_WORDS, SLOW_PRESS_MS, startReading, useBusy, type Busy, type BusyKind } from "./busy";
export { CandleChart, type CandleChartProps } from "./candlechart";
export { MAX_DRAWN, MIN_VISIBLE, type Window as CandleWindow } from "./candles";
export { ChartBlock, chartRows, type ChartBlockProps } from "./chartblock";
export {
  ChatLayout,
  CopyButton,
  DaySeparator,
  DockFrame,
  ReplyBar,
  type ChatLayoutProps,
  type DockFrameProps,
} from "./chat";
export { FilterChips, type Chip, type FilterChipsProps } from "./chips";
export { ChoiceGroups, type ChoiceGroup, type ChoiceGroupsProps, type ChoiceOption } from "./choice";
export { copyText } from "./clipboard";
export { CodeDisplay, type CodeDisplayProps } from "./codedisplay";
export { CodeView, type CodeMark, type CodeViewProps } from "./codeview";
export { AttachMenu, ComposerBox, ContextSwitch, UsageRing, type AttachMenuProps, type ComposerBoxProps, type ContextSwitchProps, type FileMeta, type MentionGroup, type MentionItem, type MentionProps, type UsageRingProps } from "./composer";
export {
  Button,
  Checkbox,
  ProgressBar,
  Segmented,
  Switch,
  TextField,
  type ButtonProps,
  type CheckboxProps,
  type ProgressProps,
  type SegmentedProps,
  type SwitchProps,
  type TextFieldProps,
} from "./controls";
export { CopyCode, type CopyCodeProps } from "./copycode";
export { Cover, type CoverProps, type CoverSize, type CoverState } from "./cover";
export { CoverageBar, type CoverageBarProps } from "./coveragebar";
export type { ChartPoint } from "./data";
export type { LineDash } from "./data";
export type { SparklineProps } from "./data";
export {
  KeyValue,
  LineChart,
  Sparkline,
  Stat,
  Table,
  type ChartSeries,
  type Column,
  type KeyValueProps,
  type LineChartProps,
  type SeriesColor,
  type StatProps,
  type TableProps,
} from "./data";
export { DataGrid, type DataGridColumn, type DataGridProps } from "./datagrid";
export {
  CellLine,
  CellButton,
  CellLink,
  CellText,
  DataTable,
  ROW_HEIGHT,
  WINDOW_FROM,
  fitColumns,
  useColumnChoice,
  type CellContext,
  type ColumnChoice,
  type DataColumn,
  type DataFooter,
  type DataSelection,
  type DataTableProps,
} from "./datatable";
export { DenseTable, DiffTable, type DenseColumn, type DenseTableProps, type DiffRow, type DiffTableProps } from "./densetable";
export { DetailsPopover, type DetailGroup, type DetailsPopoverProps } from "./detailspopover";
export {
  Adaptive,
  DeviceProvider,
  useDevice,
  usePlatformForViewport,
  useViewportWidth,
  widthClassOf,
  type AdaptiveProps,
  type Device,
  type Platform,
  type WidthClass,
} from "./device";
export { Disclosure, type DisclosureProps } from "./disclosure";
export {
  DocBody,
  DocCallout,
  DocCode,
  DocContents,
  DocHeader,
  DocHeading,
  DocJump,
  DocLetter,
  DocList,
  DocMarked,
  DocNext,
  DocOutline,
  DocPage,
  DocParagraph,
  DocResult,
  DocResults,
  DocSearch,
  DocTable,
  DocTermLink,
  DocTermRow,
  DocTerms,
  DocUsed,
  jumpTo,
  type DocContentsProps,
  type DocEntry,
  type DocGroup,
  type DocPageProps,
} from "./doc";
export { ErrorRow, type ErrorRowProps } from "./errorrow";
export { ExtLink, isHttps, type ExtLinkProps } from "./extlink";
export { FactList, FactSection, Panes, type Fact, type FactSectionProps, type PanesProps } from "./facts";
export { FeedList, TimeAgo, type FeedItem, type FeedListProps, type TimeAgoProps } from "./feed";
export {
  Badge,
  Dialog,
  EmptyState,
  Notice,
  type BadgeProps,
  type DialogProps,
  type EmptyStateProps,
  type NoticeProps,
} from "./feedback";
export { Figure, FigureViewer, type FigureImage, type FigureProps } from "./figure";
export { FigureStrip } from "./figurestrip";
export { BarChart, MiniSpark, type BarChartBar, type BarChartProps, type MiniSparkProps } from "./gauges";
export { HarnessBadge, HarnessBadgeSheet, type HarnessBadgeProps } from "./harnessbadge";
export { HARNESS_LABELS, HarnessIcon, HarnessIconSheet, isDrawnHarness, type HarnessIconProps } from "./harnessicon";
export { HarnessMenu, type HarnessMenuProps, type HarnessRow } from "./harnessmenu";
export { HarnessSelect, type HarnessChoiceRow, type HarnessSelectProps } from "./harnessselect";
export { HeatGrid, type HeatGridProps } from "./heatgrid";
export { HintButton, type HintButtonProps } from "./hint";
export { HostChips, type HostChipsProps, type HostOrigin } from "./hostchip";
export { Icon, isIconName, type IconName, type IconProps } from "./icons";
export { InstallMethod, type InstallMethodProps, type ManualLine } from "./installmethod";
export { InstallList, InstallProgress, InstallRow, type InstallItemView, type InstallListProps, type InstallProgressProps, type InstallRowProps } from "./installrow";
export {
  IDLE as INSTALL_IDLE,
  INSTALL_STAGES,
  PAIR_CODE_LENGTH,
  STAGE_LONG,
  STAGE_SHORT,
  cleanCode,
  codeComplete,
  installReducer,
  isWorking,
  panelOpen,
  stageOf,
  stageText,
  stagesOf as installStagesOf,
  type CancelState,
  type InstallConfirmView,
  type InstallEvent,
  type InstallLog,
  type InstallProgressView,
  type InstallStageId,
  type InstallState,
  type InstallStep,
  type PairProblem,
} from "./installstate";
export { ChipFilter, KindChip, KindFilter, MarketKindChip, marketKindOption, type ChipFilterOption, type ChipFilterProps, type KindChipProps, type KindFilterProps, type MarketKindChipProps } from "./kindchip";
export {
  AppPage,
  Card,
  Columns,
  Divider,
  Grid,
  PaneProvider,
  Screen,
  Spacer,
  Stack,
  Toolbar,
  WindowFrame,
  type CardProps,
  type GridProps,
  type ScreenProps,
  type Space,
  type StackProps,
} from "./layout";
export { LineSwatch, LINE_DASHES, type LineSwatchProps } from "./lineswatch";
export {
  ListToolbar,
  type FilterField,
  type FilterOption,
  type ListColumns,
  type ListFilters,
  type ListSelection,
  type ListSwitch,
  type ListToolbarProps,
} from "./listtoolbar";
export { LiveTable, type LiveColumn, type LiveTableProps } from "./livetable";
export { Skeleton, type LoadingShape, type SkeletonProps } from "./loading";
export { LogPanel, type LogLine, type LogPanelProps } from "./logpanel";
export { MainChip, type MainChipLink, type MainChipProps } from "./mainchip";
export { MainLinkProvider, useMainBlocked, useOnRemote, type MainLinkProviderProps } from "./mainlink";
export { MAIN_ONLY_SILENT, MAIN_ONLY_WHY, MainOnlyNote } from "./mainonly";
export { Mark, type MarkProps } from "./mark";
export { MarkdownReply, type MarkdownReplyProps, type ReplyPicture, type ReplyView } from "./markdownreply";
export { MarkdownTable, COLLAPSED_ROWS, sortRows, figureOf, type MarkdownTableProps } from "./markdowntable";
export { MarketCard, MarketCell, MarketGrid, type MarketCardProps, type MarketGridProps } from "./marketcard";
export { Menu, Select, type MenuGroup, type MenuItem, type MenuProps, type Option, type SelectProps, type SelectSearch } from "./menu";
export { UserBubble, OutputMessage, type FileKind, type OutputMessageProps, type SentFile, type UserBubbleProps } from "./message";
export { Meter, type MeterProps } from "./meter";
export { MetricsLine, type MetricsLineProps } from "./metricsline";
export { MetricStrip, type Metric, type MetricStripProps } from "./metricstrip";
export { ChoiceSheet, DockCard, type ChoiceField, AddButton, BottomSheet, Dot, FloatingBar, GroupCard, GroupList, Inline, Monogram, Parts, Section, WideButton, type BottomSheetProps, type DotTone, type FloatingBarProps, type GroupRow, type SectionProps } from "./mobile";
export { ModelPicker, type LevelOption, type ModelPickerProps, type ModelRow } from "./modelpicker";
export { useReducedMotion } from "./motion";
export { MultiSelect, type MultiSelectProps } from "./multiselect";
export type { NavTarget } from "./navlink";
export { NoticeLine } from "./notice";
export { NumberField, SliderField, type NumberFieldProps, type SliderFieldProps } from "./numberfield";
export { OwnerBadge, PluginId, type OwnerBadgeProps, type OwnerBadgeTier, type PluginIdProps } from "./ownerbadge";
export { Palette, type PaletteGroup, type PaletteHint, type PaletteOption, type PaletteProps } from "./palette";
export { ParamChips, type ParamChipsProps } from "./paramchips";
export {
  DAY_MS,
  DEFAULT_PERIOD,
  QUICK_PERIODS,
  addDays,
  dayOf,
  dayStart,
  dayWords,
  inPeriod,
  isDefaultPeriod,
  periodLabel,
  periodOf,
  periodOfAddress,
  periodParams,
  periodSentence,
  periodWindow,
  periodWords,
  rangeProblems,
  samePeriod,
  widerPeriod,
  withPeriod,
  type PeriodWindow,
  type RangeLimits,
} from "./period";
export { PeriodPicker, type PeriodPickerProps } from "./periodpicker";
export { PlainText, isLongText, COLLAPSED_LINES, type PlainTextProps } from "./plaintext";
export { PluginBar, PluginFrame, LiveMark, type LiveMarkProps, type PluginBarProps, type PluginFrameProps } from "./pluginframe";
export { pointerTime, LOCAL_ZONE, type Zone } from "./pointer";
export { Popover, PopoverList, PopoverNote, PopoverRow, type PopoverProps, type PopoverRowProps } from "./popover";
export { PriceChart, type PriceBar, type PriceChartProps } from "./pricechart";
export { ProviderSelect, type ProviderSelectProps } from "./providerselect";
export { QueueList, type QueueListProps, type QueueRow } from "./queuelist";
export { Quote, type QuoteProps } from "./quote";
export { ReasoningRow, type ReasoningRowProps } from "./reasoningrow";
export { ReorderList, movedIn, type ReorderItem, type ReorderListProps } from "./reorderlist";
export { isAppAddress } from "./richparse";
export { RichText, type RichTextProps } from "./richtext";
export { RowList, type RowItem, type RowListProps } from "./rowlist";
export { RowMenu, type RowMenuProps } from "./rowmenu";
export { RowSpark, type RowSparkProps } from "./rowspark";
export { RowSwitch } from "./rowswitch";
export { RunLegend, RunStrip, RunTimeline, type RunMarkState, type RunTimelineProps, type TimelineMark, type TimelineRow, type TimelineTick } from "./runtimeline";
export { ScrollTable, type ScrollTableProps } from "./scrolltable";
export type { GridCell } from "./scrub";
export { SearchField, type SearchFieldProps } from "./searchfield";
export { SecretField, type SecretFieldProps } from "./secret";
export {
  SectionHeader,
  SectionNavProvider,
  SectionTabs,
  useSectionNav,
  type SectionHeaderProps,
  type SectionNav,
  type SectionTab,
  type SectionTabsProps,
} from "./sectiontabs";
export { NewSessionMenu, SessionChoices, type NewSessionMenuProps, type SessionChoicesProps, type SessionHarness, type SessionHit } from "./sessionmenu";
export { SessionSwitch, type SessionSwitchProps } from "./sessionswitch";
export { SessionTabs, type SessionTab, type SessionTabsProps } from "./sessiontabs";
export { BareField, SectionLinks, SettingList, SettingRow, SettingSection } from "./settingrows";
export { Facts, Sheet, SplitPanel, type FactGroup, type FactRow, type SheetProps, type SplitPanelProps } from "./sheet";
export { ShotViewer, type ShotItem, type ShotViewerProps } from "./shotviewer";
export {
  Sidebar,
  SidebarAgent,
  SidebarAgents,
  SidebarBlock,
  SidebarLink,
  SidebarMore,
  SidebarNote,
  SidebarPlugins,
  type SidebarAgentProps,
  type SidebarAgentsProps,
  type SidebarLinkProps,
  type SidebarPluginItem,
  type SidebarProps,
} from "./sidebar";
export { SkillFile, type SkillFileProps } from "./skillfile";
export { Slider, type SliderProps } from "./slider";
export { Spinner, type SpinnerProps } from "./spinner";
export { SqlEditor, type SqlEditorProps } from "./sqleditor";
export { StackedChart, type StackedChartProps, type StackedPanel, type StackedPoint, type StackedKind } from "./stackedchart";
export { StatBar, type BarStat } from "./statbar";
export { StateDot, type StateDotProps } from "./statedot";
export { StatusChip, type StatusChipProps, type StatusTone } from "./statuschip";
export { StepLine, type StepLineItem, type StepLineProps } from "./stepline";
export { Stepper, type StepperProps, type StepperState, type StepperStep } from "./stepper";
export { Steps, type StepItem, type StepsProps, type StepState } from "./steps";
export { SymbolChips, type SymbolChipsProps } from "./symbolchips";
export { Tabs, type TabOption, type TabsProps } from "./tabs";
export { Code, Heading, Kbd, Text, type TextProps, type TextSize, type Tone } from "./text";
export { TextArea, type TextAreaProps } from "./textarea";
export { ToastStack, type ToastItem, type ToastStackProps } from "./toast";
export { ToolbarSearch, type ToolbarSearchProps } from "./toolbarsearch";
export { ToolCall, ToolFold, type ToolCallKind, type ToolCallProps, type ToolCallStatus, type ToolFoldProps } from "./toolcall";
export { CellFill, CellIndent, CellToggle, SideChip, TableNote, TypeChip, type CellFillProps, type CellToggleProps, type TypeChipProps } from "./tradingcells";
export { Transcript, type TranscriptProps, type TranscriptRowData } from "./transcript";
export { WINDOW_SIZE, nearEnd, windowOf, type RowWindow } from "./transcriptwindow";
export { UpdatingMark } from "./updatingmark";
export { VersionLog, type VersionLogProps, type VersionLogSection } from "./versionlog";
export { ViewBars, type ViewBarsProps, type ViewBarsSeries } from "./viewbars";
export { ViewCandles, bucketCandles, type ViewCandlesProps } from "./viewcandles";
export type { ChartHeight } from "./viewchartkit";
export { formatValue, formatSigned, formatAxis, decimate, summarize, type ViewFormatSpec, type ViewToneName } from "./viewformat";
export { ViewLines, type ViewLinesProps, type ViewLinesSeries } from "./viewlines";
export { ViewMetric, ViewProgress, ViewGauge, type ViewMetricProps, type ViewProgressProps, type ViewGaugeProps, type ViewGaugeZone } from "./viewmetric";
export { ControlStatus, FocusFirst, ScrollBox, Verbatim, type ControlStatusProps, type ScrollBoxProps } from "./viewparts";
export { ViewSpark, type ViewSparkProps } from "./viewspark";
export { ViewFrame, type ViewFrameProps, type ViewStatus } from "./viewstate";
export { ViewTable, type ViewCell, type ViewTableColumn, type ViewTableProps } from "./viewtable";
export {
  BarCopy,
  BarGroup,
  BarGroupText,
  BarLink,
  BarNote,
  BarToggle,
  DockSize,
  SideBySide,
  TopBar,
  Workspace,
  type BarLinkProps,
  type BarToggleProps,
  type DockSizeProps,
  type TopBarProps,
  type ViewLink,
  type WorkspaceProps,
} from "./workspace";
// The language: a menu offers LANGUAGES and calls setLang; what the primitives show is translated for it.
export { LANGUAGES, useLang, useT, type Lang } from "../../i18n";
