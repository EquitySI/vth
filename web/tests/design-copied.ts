// The controls copied from the design with UX-08c (the design system's primitives the app did not have yet). Each is
// drawn by its own test beside it in web/src/design/primitives/; the packages that build the screens using them draw them
// there. The kit's test names them through this list, so a new export still has to be drawn or listed.
export const COPIED: ReadonlySet<string> = new Set([
  "AgentCard", "AgentListCard", "AgentMessage", "ArtMark", "AttachMenu", "AttachTile", "Avatar", "AvatarCrop",
  "AvatarPicker", "BarChart", "CandleChart", "CellButton", "CellFill", "CellIndent", "CellLine", "CellLink",
  "CellText", "CellToggle", "ChartBlock", "ChipFilter", "ComposerBox", "ContextSwitch", "ControlStatus", "Cover",
  "DataTable", "DetailsPopover", "DocBody", "DocCallout", "DocCode", "DocContents", "DocHeader", "DocHeading",
  "DocJump", "DocLetter", "DocList", "DocMarked", "DocNext", "DocOutline", "DocPage", "DocParagraph", "DocResult",
  "DocResults", "DocSearch", "DocTable", "DocTermLink", "DocTermRow", "DocTerms", "DocUsed", "DockSize", "ErrorRow", "ExtLink",
  "Figure", "FigureStrip", "FigureViewer", "FocusFirst", "HarnessBadge", "HarnessBadgeSheet", "HarnessIcon",
  "HarnessIconSheet", "HarnessMenu", "HarnessSelect", "HostChips", "InstallList", "InstallMethod", "InstallProgress",
  "InstallRow", "KindChip", "KindFilter", "ListToolbar", "LiveMark", "LiveTable", "LogPanel", "MarkdownReply",
  "MarkdownTable", "MarketCard", "MarketCell", "MarketGrid",
  "MarketKindChip", "MetricsLine", "MiniSpark", "ModelPicker", "MultiSelect", "NewSessionMenu", "NoticeLine",
  "NumberField", "OutputMessage", "OwnerBadge", "ParamChips", "PeriodPicker", "PictureMock", "PlainText", "PluginBar",
  "PluginFrame", "PluginId", "ProviderSelect", "QueueList", "Quote", "ReasoningRow", "ReorderList", "RowIcon", "RowMenu", "RowSpark",
  "ScrollBox", "SectionHeader", "SectionNavProvider", "SectionTabs", "SessionChoices", "SessionSwitch", "SessionTabs",
  "ShotViewer", "SideChip", "SkillFile", "Slider", "SliderField", "StackedChart", "StatusChip", "Stepper",
  "SymbolChips", "TableNote", "ThemeArt", "TileChoice", "ToolCall", "ToolFold", "Transcript", "TypeChip", "UsageRing", "UserBubble", "Verbatim",
  "VersionLog", "ViewBars", "ViewCandles", "ViewFrame", "ViewGauge", "ViewLines", "ViewMetric", "ViewProgress",
  "ViewSpark", "ViewTable",
]);
