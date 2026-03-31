"""
NOVA Clawd Integration
========================
Claude Code leaked snapshot থেকে সব tools এবং commands load করে।
NOVA-র Brain এই registry দিয়ে সব control করে।

Tools: 184 entries (43 categories)
Commands: 207 slash commands
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from loguru import logger


# ── Data Models ────────────────────────────────────────────────────────────

@dataclass
class ClawdTool:
    name: str
    responsibility: str
    source_hint: str
    category: str

    @property
    def is_main(self) -> bool:
        """Sub-file না, main tool কিনা"""
        return self.name[0].isupper() and "Tool" in self.name

    def describe(self) -> str:
        return f"{self.name}: {self.responsibility}"


@dataclass
class ClawdCommand:
    name: str
    responsibility: str
    source_hint: str

    @property
    def slash_name(self) -> str:
        return self.name.lstrip("/")

    def describe(self) -> str:
        return f"/{self.slash_name}: {self.responsibility}"


# ── Registry ───────────────────────────────────────────────────────────────

class ClawdRegistry:
    """
    NOVA Brain-এর tool/command knowledge base।
    Claude Code এর সম্পূর্ণ tool ও command তালিকা এখানে।
    """

    def __init__(self, data_dir: Path | str | None = None):
        self._tools:    list[ClawdTool]    = []
        self._commands: list[ClawdCommand] = []

        if data_dir is None:
            # Default: tools/clawd/ relative to this file
            data_dir = Path(__file__).parent / "clawd"

        self._load(Path(data_dir))

    def _load(self, data_dir: Path) -> None:
        tools_path    = data_dir / "tools_snapshot.json"
        commands_path = data_dir / "commands_snapshot.json"

        if tools_path.exists():
            raw = json.loads(tools_path.read_text(encoding="utf-8"))
            for entry in raw:
                src  = entry.get("source_hint", "")
                cat  = src.split("/")[1] if "/" in src else src
                self._tools.append(ClawdTool(
                    name=entry["name"],
                    responsibility=entry.get("responsibility", ""),
                    source_hint=src,
                    category=cat,
                ))
            logger.info("ClawdRegistry: loaded {} tools", len(self._tools))
        else:
            logger.warning("ClawdRegistry: tools_snapshot.json not found at {}", data_dir)

        if commands_path.exists():
            raw = json.loads(commands_path.read_text(encoding="utf-8"))
            seen = set()
            for entry in raw:
                name = entry["name"].lstrip("/")
                if name not in seen:
                    seen.add(name)
                    self._commands.append(ClawdCommand(
                        name=name,
                        responsibility=entry.get("responsibility", ""),
                        source_hint=entry.get("source_hint", ""),
                    ))
            logger.info("ClawdRegistry: loaded {} unique commands", len(self._commands))
        else:
            logger.warning("ClawdRegistry: commands_snapshot.json not found at {}", data_dir)

    # ── Lookup ─────────────────────────────────────────────────────────────

    def get_tool(self, name: str) -> Optional[ClawdTool]:
        n = name.lower()
        return next((t for t in self._tools if t.name.lower() == n), None)

    def get_command(self, name: str) -> Optional[ClawdCommand]:
        n = name.lstrip("/").lower()
        return next((c for c in self._commands if c.slash_name.lower() == n), None)

    def find_tools(self, query: str, limit: int = 10) -> list[ClawdTool]:
        q = query.lower()
        return [t for t in self._tools
                if q in t.name.lower() or q in t.category.lower()][:limit]

    def find_commands(self, query: str, limit: int = 10) -> list[ClawdCommand]:
        q = query.lower()
        return [c for c in self._commands
                if q in c.slash_name.lower()][:limit]

    # ── Summary for Brain ──────────────────────────────────────────────────

    def tools_for_prompt(self) -> str:
        """
        Brain এর system prompt-এ inject করার জন্য।
        শুধু main tools (Tool suffix, uppercase) দেখাও।
        """
        mains = [t for t in self._tools if t.is_main]
        categories: dict[str, list[str]] = {}
        for t in mains:
            categories.setdefault(t.category, []).append(t.name)

        lines = ["### Claude Code Tools (via NOVA Brain):"]
        for cat in sorted(categories):
            names = categories[cat]
            lines.append(f"**{cat}**: {', '.join(names)}")
        return "\n".join(lines)

    def commands_for_prompt(self) -> str:
        """Slash commands summary"""
        # Group by prefix
        groups: dict[str, list[str]] = {}
        session_cmds = {"clear","compact","resume","rename","rewind","session","cost","stats","usage","context","memory"}
        model_cmds   = {"model","effort","fast","thinkback","ultraplan","output-style"}
        code_cmds    = {"diff","review","commit","branch","files","plan","tasks"}
        config_cmds  = {"config","hooks","permissions","sandbox-toggle","theme","keybindings","vim"}
        web_cmds     = {"desktop","chrome","mobile","ide"}
        github_cmds  = {"install-github-app","pr_comments","autofix-pr","commit-push-pr"}
        plugin_cmds  = {"plugin","skills","mcp"}

        def classify(name):
            if name in session_cmds: return "Session"
            if name in model_cmds:   return "Model"
            if name in code_cmds:    return "Code"
            if name in config_cmds:  return "Config"
            if name in web_cmds:     return "Web/UI"
            if name in github_cmds:  return "GitHub"
            if name in plugin_cmds:  return "Plugin"
            return "Other"

        for c in self._commands:
            grp = classify(c.slash_name)
            groups.setdefault(grp, []).append(f"/{c.slash_name}")

        lines = ["### Slash Commands (via NOVA Brain):"]
        for grp in ["Session","Model","Code","Config","Web/UI","GitHub","Plugin","Other"]:
            if grp in groups:
                lines.append(f"**{grp}**: {', '.join(groups[grp][:8])}")
        return "\n".join(lines)

    def full_context_for_brain(self) -> str:
        """Brain-এর system prompt-এ সম্পূর্ণ context"""
        return f"""
{self.tools_for_prompt()}

{self.commands_for_prompt()}

### Tool Categories Available:
- **File Operations**: FileReadTool, FileEditTool, FileWriteTool, GlobTool, GrepTool
- **Execution**: BashTool, PowerShellTool, REPLTool
- **Web**: WebFetchTool, WebSearchTool
- **Agents**: AgentTool, planAgent, verificationAgent, exploreAgent
- **Tasks**: TodoWriteTool, TaskCreateTool, TaskListTool, TaskUpdateTool
- **Code Intelligence**: LSPTool, NotebookEditTool
- **MCP**: MCPTool, ListMcpResourcesTool, ReadMcpResourceTool
- **Scheduling**: CronCreateTool, CronDeleteTool, CronListTool
- **Skills**: SkillTool
- **Teams**: TeamCreateTool, TeamDeleteTool, SendMessageTool
""".strip()

    # ── Stats ──────────────────────────────────────────────────────────────

    @property
    def tool_count(self) -> int:
        return len(self._tools)

    @property
    def command_count(self) -> int:
        return len(self._commands)

    def stats(self) -> dict:
        cats = {}
        for t in self._tools:
            cats[t.category] = cats.get(t.category, 0) + 1
        return {
            "total_tools":    self.tool_count,
            "total_commands": self.command_count,
            "categories":     len(cats),
            "top_categories": sorted(cats.items(), key=lambda x: -x[1])[:5],
        }


# ── Singleton ──────────────────────────────────────────────────────────────

_registry: ClawdRegistry | None = None


def get_registry() -> ClawdRegistry:
    global _registry
    if _registry is None:
        _registry = ClawdRegistry()
    return _registry
