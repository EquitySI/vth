// The design system. Screens use these and nothing else: no HTML element, className or style.
// Each one has props that a React Native version can take as they are.
export { AppShell, ListDetail, type AppShellProps, type Destination, type ListDetailProps } from "./appshell";
export { BotAvatar, ChatLayout, CopyButton, DaySeparator, ReplyBar, type ChatLayoutProps } from "./chat";
export { Composer, type ComposerMention, type ComposerProps } from "./composer";
export { SessionSwitch, type SessionSwitchProps } from "./sessionswitch";
export { Transcript, type TranscriptProps, type TranscriptRowData } from "./transcript";
export { NoticeLine, OutputMessage, UserBubble, type OutputMessageProps, type UserBubbleProps } from "./message";
export { ReasoningRow } from "./reasoningrow";
export { ToolCall, ToolFold } from "./toolcall";
export { AgentMessage, type AgentMessageProps } from "./agentmessage";
export { ErrorRow, type ErrorRowProps } from "./errorrow";
export { QueueList, type QueueListProps } from "./queuelist";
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
  type ShellHost,
  type WidthClass,
} from "./device";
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
export { Skeleton, Spinner, type LoadingShape, type SkeletonProps } from "./loading";
export { UpdatingMark } from "./updatingmark";
export { Icon, type IconName, type IconProps } from "./icons";
export { KeyboardRoom } from "./keyboard";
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
export { Code, Heading, Kbd, Text, type TextProps, type TextSize, type Tone } from "./text";
export {
  BarCopy,
  BarGroup,
  BarGroupText,
  BarLink,
  BarNote,
  BarToggle,
  SideBySide,
  TopBar,
  Workspace,
  type BarLinkProps,
  type BarToggleProps,
  type TopBarProps,
  type ViewLink,
  type WorkspaceProps,
} from "./workspace";
export { CodeDisplay, type CodeDisplayProps } from "./codedisplay";
export { Steps, type StepItem, type StepsProps, type StepState } from "./steps";
export { RowList, type RowItem, type RowListProps } from "./rowlist";
export { ScrollTable, type ScrollTableProps } from "./scrolltable";
export { ChoiceGroups, type ChoiceGroup, type ChoiceGroupsProps, type ChoiceOption } from "./choice";
export { Mark, type MarkProps } from "./mark";
export { SecretField, type SecretFieldProps } from "./secret";
export { Tabs, type TabOption, type TabsProps } from "./tabs";
export { LineSwatch, LINE_DASHES, type LineSwatchProps } from "./lineswatch";
export { CoverageBar, type CoverageBarProps } from "./coveragebar";
export type { LineDash } from "./data";
export { Palette, type PaletteGroup, type PaletteHint, type PaletteOption, type PaletteProps } from "./palette";
export { TextArea, type TextAreaProps } from "./textarea";
export { CopyCode, type CopyCodeProps } from "./copycode";
export { CodeView, type CodeMark, type CodeViewProps } from "./codeview";
export { HeatGrid, type HeatGridProps } from "./heatgrid";
export { FeedList, TimeAgo, type FeedItem, type FeedListProps, type TimeAgoProps } from "./feed";
export { ActionBar, type ActionBarProps } from "./actionbar";
export { ToastStack, type ToastItem, type ToastStackProps } from "./toast";
export { Menu, Select, type MenuGroup, type MenuItem, type MenuProps, type Option, type SelectProps, type SelectSearch } from "./menu";
export { RichText, type RichTextProps } from "./richtext";
export { isAppAddress } from "./richparse";
export {
  Sidebar,
  SidebarBot,
  SidebarLink,
  SidebarBlock,
  SidebarLeaf,
  SidebarMore,
  SidebarNote,
  SidebarSection,
  SidebarTree,
  type SidebarLinkProps,
  type SidebarBotProps,
  type SidebarLeafProps,
  type SidebarProps,
  type SidebarSectionProps,
} from "./sidebar";
export { PaneHint } from "./panehint";
export { Avatar, type AvatarProps } from "./avatar";
export { HarnessBadge } from "./harnessbadge";
export { ChatPage, ChatStart, ModelButton } from "./appchat";
export { NeedsBell, RowMark, WorkMark } from "./workmark";
export { AccentArt, AgentViewArt, DensityArt, FeedSketch, PreviewBox, RowIcon, TextSizeArt, ThemeArt, TileChoice, type FeedSketchCard, type TileChoiceProps, type TileOption } from "./appsettings";
export { ReorderList, type ReorderItem, type ReorderListProps } from "./reorderlist";
export { Popover, PopoverList, PopoverNote, PopoverRow, type PopoverProps, type PopoverRowProps } from "./popover";
export type { NavTarget } from "./navlink";
export { DataGrid, type DataGridColumn, type DataGridProps } from "./datagrid";
export { SqlEditor, type SqlEditorProps } from "./sqleditor";
export { FilterChips, type Chip, type FilterChipsProps } from "./chips";
export { FactList, FactSection, Panes, type Fact, type FactSectionProps, type PanesProps } from "./facts";
export { SearchField, type SearchFieldProps } from "./searchfield";
export { MetricStrip, type Metric, type MetricStripProps } from "./metricstrip";
export type { SparklineProps } from "./data";
export type { GridCell } from "./scrub";
export { StatBar, type BarStat } from "./statbar";
export { DenseTable, DiffTable, type DenseColumn, type DenseTableProps, type DiffRow, type DiffTableProps } from "./densetable";
export { Facts, Sheet, SplitPanel, type FactGroup, type FactRow, type SheetProps, type SplitPanelProps } from "./sheet";
export { ToolbarSearch, type ToolbarSearchProps } from "./toolbarsearch";
export { BareField, SectionLinks, SettingList, SettingRow, SettingSection } from "./settingrows";
export { Meter, type MeterProps } from "./meter";
export { RowSwitch } from "./rowswitch";
export { BlockTable, type BlockColumn, type BlockRow, type BlockTableProps } from "./blocktable";
export { HintButton, type HintButtonProps } from "./hint";
export { PriceChart, type PriceBar, type PriceChartProps } from "./pricechart";
export { pointerTime, LOCAL_ZONE, type Zone } from "./pointer";
export type { ChartPoint } from "./data";
export { StepLine, type StepLineItem, type StepLineProps } from "./stepline";
export { StateDot, type StateDotProps } from "./statedot";
export { RunLegend, RunStrip, RunTimeline, type RunMarkState, type RunTimelineProps, type TimelineMark, type TimelineRow, type TimelineTick } from "./runtimeline";
export { ChoiceSheet, DockCard, type ChoiceField, AddButton, BottomSheet, Dot, FloatingBar, GroupCard, GroupList, Inline, Monogram, Parts, Section, WideButton, type BottomSheetProps, type DotTone, type FloatingBarProps, type GroupRow, type SectionProps } from "./mobile";
// The language: a menu offers LANGUAGES and calls setLang; what the primitives show is translated for it.
export { LANGUAGES, useLang, useT, type Lang } from "../i18n";
