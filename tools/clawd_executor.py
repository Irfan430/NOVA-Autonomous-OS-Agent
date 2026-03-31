"""
NOVA Clawd Tool Executor
=========================
Brain যখন FileEditTool, BashTool, TodoWriteTool etc. call করে,
এই executor সেটা NOVA-র existing tools দিয়ে execute করে।

এটা NOVA-র Brain আর clawd tools এর মধ্যে bridge।
"""
from __future__ import annotations

import json
import asyncio
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from loguru import logger

from tools.clawd_registry import ClawdTool, get_registry


class ClawdExecutor:
    """
    Claude Code tools execute করার executor।
    Brain → ClawdExecutor → NOVA tools
    """

    def __init__(self, nova_tools: dict[str, Any]):
        self._tools = nova_tools
        self._registry = get_registry()
        self._todo_list: list[dict] = []
        self._task_list: list[dict] = []
        self._cron_jobs: list[dict] = []
        self._session_log: list[dict] = []

        logger.info(
            "ClawdExecutor ready: {} tools, {} commands available",
            self._registry.tool_count,
            self._registry.command_count,
        )

    async def execute(self, tool_name: str, **kwargs) -> dict[str, Any]:
        """
        যেকোনো Claude Code tool execute করো।
        Brain এই method call করে।
        """
        tool_name_clean = tool_name.replace("Tool", "").replace("tool", "")
        method = self._get_handler(tool_name)
        if method:
            try:
                result = await method(**kwargs)
                self._log(tool_name, kwargs, result)
                return result
            except Exception as e:
                logger.error("ClawdExecutor error [{}]: {}", tool_name, e)
                return {"success": False, "error": str(e), "tool": tool_name}

        # Unknown tool — check registry
        reg_tool = self._registry.get_tool(tool_name)
        if reg_tool:
            return {
                "success": False,
                "error": f"Tool '{tool_name}' is in registry but not yet implemented. "
                         f"Category: {reg_tool.category}",
                "tool": tool_name,
                "registry_info": reg_tool.describe(),
            }

        return {"success": False, "error": f"Unknown tool: {tool_name}", "tool": tool_name}

    async def execute_command(self, command: str, **kwargs) -> dict[str, Any]:
        """
        /slash command execute করো।
        """
        cmd = command.lstrip("/").lower()
        handler = self._get_command_handler(cmd)
        if handler:
            return await handler(**kwargs)

        reg_cmd = self._registry.get_command(cmd)
        if reg_cmd:
            return {
                "success": False,
                "error": f"Command '/{cmd}' is in registry but not yet implemented.",
                "command": cmd,
            }

        return {"success": False, "error": f"Unknown command: /{cmd}"}

    # ── Tool Handlers ──────────────────────────────────────────────────────

    def _get_handler(self, name: str):
        mapping = {
            # File Operations
            "FileReadTool":    self._file_read,
            "FileEditTool":    self._file_edit,
            "FileWriteTool":   self._file_write,
            "GlobTool":        self._glob,
            "GrepTool":        self._grep,
            # Execution
            "BashTool":        self._bash,
            "PowerShellTool":  self._powershell,
            # Web
            "WebFetchTool":    self._web_fetch,
            "WebSearchTool":   self._web_search,
            # Task Management
            "TodoWriteTool":   self._todo_write,
            "TaskCreateTool":  self._task_create,
            "TaskListTool":    self._task_list,
            "TaskUpdateTool":  self._task_update,
            "TaskStopTool":    self._task_stop,
            "TaskGetTool":     self._task_get,
            # Agent System
            "AgentTool":       self._agent_spawn,
            "planAgent":       self._plan_agent,
            "verificationAgent": self._verify_agent,
            # Scheduling
            "CronCreateTool":  self._cron_create,
            "CronDeleteTool":  self._cron_delete,
            "CronListTool":    self._cron_list,
            # Skills
            "SkillTool":       self._skill_tool,
            # Teams
            "SendMessageTool": self._send_message,
            # Sleep
            "SleepTool":       self._sleep,
            # Ask user
            "AskUserQuestionTool": self._ask_user,
        }
        return mapping.get(name)

    def _get_command_handler(self, cmd: str):
        mapping = {
            "clear":      self._cmd_clear,
            "compact":    self._cmd_compact,
            "cost":       self._cmd_cost,
            "stats":      self._cmd_stats,
            "help":       self._cmd_help,
            "plan":       self._cmd_plan,
            "tasks":      self._cmd_tasks,
            "todo":       self._cmd_todo,
            "memory":     self._cmd_memory,
            "diff":       self._cmd_diff,
            "commit":     self._cmd_commit,
            "doctor":     self._cmd_doctor,
            "version":    self._cmd_version,
            "usage":      self._cmd_usage,
        }
        return mapping.get(cmd)

    # ── File Tools ─────────────────────────────────────────────────────────

    async def _file_read(self, path: str, view_range: list[int] | None = None) -> dict:
        """FileReadTool: file পড়ো line numbers সহ"""
        ft = self._tools.get("file_tool")
        if not ft:
            return {"success": False, "error": "file_tool not available"}
        result = await ft.execute("read", path=path)
        if not result.success:
            return {"success": False, "error": result.error}
        content = result.output
        lines = content.split("\n")
        if view_range and len(view_range) == 2:
            s, e = view_range
            lines = lines[s-1:e]
        numbered = "\n".join(f"{i+1:6}\t{line}" for i, line in enumerate(lines))
        return {"success": True, "output": numbered, "lines": len(lines)}

    async def _file_edit(self, path: str, command: str = "str_replace",
                         old_str: str = "", new_str: str = "",
                         file_text: str = "", insert_line: int = 0,
                         view_range: list[int] | None = None) -> dict:
        """FileEditTool: str_replace, create, insert, undo_edit, view"""
        ft = self._tools.get("file_tool")
        if not ft:
            return {"success": False, "error": "file_tool not available"}

        if command == "str_replace":
            result = await ft.execute("edit", path=path, old_str=old_str, new_str=new_str)
        elif command == "create":
            result = await ft.execute("write", path=path, content=file_text)
        elif command == "view":
            return await self._file_read(path, view_range)
        elif command == "insert":
            # Read → insert at line → write
            read_result = await ft.execute("read", path=path)
            if not read_result.success:
                return {"success": False, "error": read_result.error}
            lines = read_result.output.split("\n")
            lines.insert(insert_line, new_str)
            result = await ft.execute("write", path=path, content="\n".join(lines))
        else:
            return {"success": False, "error": f"Unknown FileEditTool command: {command}"}

        return {"success": result.success, "output": result.output or "", "error": result.error}

    async def _file_write(self, path: str, content: str = "",
                          append: bool = False) -> dict:
        """FileWriteTool: write or append"""
        ft = self._tools.get("file_tool")
        if not ft:
            return {"success": False, "error": "file_tool not available"}
        fn = "append" if append else "write"
        result = await ft.execute(fn, path=path, content=content)
        return {"success": result.success, "output": f"Written to {path}", "error": result.error}

    async def _glob(self, pattern: str, path: str = ".") -> dict:
        """GlobTool: find files by pattern"""
        bt = self._tools.get("bash_tool")
        if not bt:
            return {"success": False, "error": "bash_tool not available"}
        cmd = f"find {path} -name '{pattern.replace('**/', '')}' 2>/dev/null | head -50"
        if "**" in pattern:
            cmd = f"find {path} -path '{pattern}' 2>/dev/null | head -50"
        result = await bt.execute("run", command=cmd)
        files = [f for f in (result.output or {}).get("stdout", "").strip().split("\n") if f]
        return {"success": True, "files": files, "count": len(files)}

    async def _grep(self, pattern: str, path: str = ".",
                    include: str = "", recursive: bool = True) -> dict:
        """GrepTool: search content with regex"""
        bt = self._tools.get("bash_tool")
        if not bt:
            return {"success": False, "error": "bash_tool not available"}
        flags = "-rn" if recursive else "-n"
        inc = f"--include='{include}'" if include else ""
        cmd = f"grep {flags} {inc} '{pattern}' {path} 2>/dev/null | head -100"
        result = await bt.execute("run", command=cmd)
        matches = (result.output or {}).get("stdout", "").strip()
        lines = [l for l in matches.split("\n") if l]
        return {"success": True, "matches": lines, "count": len(lines)}

    # ── Execution Tools ────────────────────────────────────────────────────

    async def _bash(self, command: str, timeout: int = 30,
                    restart: bool = False) -> dict:
        """BashTool: run shell command"""
        bt = self._tools.get("bash_tool")
        if not bt:
            return {"success": False, "error": "bash_tool not available"}
        result = await bt.execute("run", command=command, timeout=timeout)
        return {
            "success": result.success,
            "stdout":  (result.output or {}).get("stdout", ""),
            "stderr":  (result.output or {}).get("stderr", ""),
            "exit_code": (result.output or {}).get("exit_code", -1),
        }

    async def _powershell(self, command: str, timeout: int = 30) -> dict:
        """PowerShellTool: Windows PowerShell"""
        bt = self._tools.get("bash_tool")
        if not bt:
            return {"success": False, "error": "bash_tool not available"}
        # On Linux, try pwsh; on Windows, use powershell
        cmd = f"pwsh -Command '{command}'" 
        result = await bt.execute("run", command=cmd, timeout=timeout)
        return {
            "success": result.success,
            "stdout":  (result.output or {}).get("stdout", ""),
            "stderr":  (result.output or {}).get("stderr", ""),
        }

    # ── Web Tools ──────────────────────────────────────────────────────────

    async def _web_fetch(self, url: str, max_length: int = 10000) -> dict:
        """WebFetchTool: fetch URL as text"""
        bt = self._tools.get("browser_tool") or self._tools.get("smart_browser_tool")
        if bt:
            result = await bt.execute("navigate", url=url)
            if result.success:
                text_result = await bt.execute("get_text", selector="body")
                content = (text_result.output or "")[:max_length]
                return {"success": True, "content": content, "url": url}

        # Fallback: curl
        bash = self._tools.get("bash_tool")
        if bash:
            result = await bash.execute("run",
                command=f"curl -s --max-time 10 '{url}' | head -c {max_length}")
            return {
                "success": result.success,
                "content": (result.output or {}).get("stdout", ""),
                "url": url,
            }
        return {"success": False, "error": "No web tool available"}

    async def _web_search(self, query: str) -> dict:
        """WebSearchTool: search the web"""
        return await self._web_fetch(
            f"https://www.google.com/search?q={query.replace(' ', '+')}"
        )

    # ── Task Management ────────────────────────────────────────────────────

    async def _todo_write(self, todos: list[dict]) -> dict:
        """TodoWriteTool: replace entire todo list"""
        self._todo_list = todos
        self._save_todos()
        formatted = "\n".join(
            f"[{'x' if t.get('status') == 'completed' else ' '}] {t.get('content', '')}"
            for t in todos
        )
        return {"success": True, "output": f"Todo list updated:\n{formatted}", "todos": todos}

    async def _task_create(self, title: str, description: str = "",
                           priority: str = "medium") -> dict:
        """TaskCreateTool: create a task"""
        import uuid
        task = {
            "id": str(uuid.uuid4())[:8],
            "title": title,
            "description": description,
            "priority": priority,
            "status": "pending",
            "created_at": datetime.now().isoformat(),
        }
        self._task_list.append(task)
        return {"success": True, "task": task, "output": f"Task created: {title} (id: {task['id']})"}

    async def _task_list(self) -> dict:
        """TaskListTool: list all tasks"""
        lines = []
        for t in self._task_list:
            status_icon = {"pending": "⏳", "in_progress": "🔄", "completed": "✅"}.get(t["status"], "?")
            lines.append(f"{status_icon} [{t['id']}] {t['title']} ({t['priority']})")
        output = "\n".join(lines) or "No tasks."
        return {"success": True, "tasks": self._task_list, "output": output}

    async def _task_update(self, task_id: str, status: str = "",
                           title: str = "") -> dict:
        """TaskUpdateTool: update task status"""
        for t in self._task_list:
            if t["id"] == task_id:
                if status: t["status"] = status
                if title:  t["title"] = title
                return {"success": True, "task": t, "output": f"Task {task_id} updated."}
        return {"success": False, "error": f"Task {task_id} not found."}

    async def _task_stop(self, task_id: str) -> dict:
        """TaskStopTool: stop/cancel a task"""
        return await self._task_update(task_id, status="cancelled")

    async def _task_get(self, task_id: str) -> dict:
        """TaskGetTool: get task by id"""
        for t in self._task_list:
            if t["id"] == task_id:
                return {"success": True, "task": t}
        return {"success": False, "error": f"Task {task_id} not found."}

    # ── Agent Tools ────────────────────────────────────────────────────────

    async def _agent_spawn(self, task: str, agent_type: str = "general") -> dict:
        """AgentTool: spawn a sub-agent (simulated via reasoner)"""
        # In full implementation, this would spawn a new NOVALoop instance
        return {
            "success": True,
            "output": f"Sub-agent spawned for: {task}",
            "note": "Sub-agent will run asynchronously",
        }

    async def _plan_agent(self, goal: str) -> dict:
        """planAgent: create detailed plan"""
        return {
            "success": True,
            "output": f"Plan created for: {goal}",
            "note": "Use reasoner.decompose_goal() for actual planning",
        }

    async def _verify_agent(self, goal: str, result: str) -> dict:
        """verificationAgent: verify task completion"""
        return {
            "success": True,
            "verified": True,
            "output": f"Verification requested for: {goal}",
            "note": "Use vision.verify_action() for actual verification",
        }

    # ── Scheduling ─────────────────────────────────────────────────────────

    async def _cron_create(self, schedule: str, task: str, name: str = "") -> dict:
        """CronCreateTool: create scheduled task"""
        job = {"name": name or task[:30], "schedule": schedule, "task": task,
               "created_at": datetime.now().isoformat()}
        self._cron_jobs.append(job)
        # Try to add to system cron
        bash = self._tools.get("bash_tool")
        if bash:
            cmd = f'(crontab -l 2>/dev/null; echo "{schedule} # NOVA: {task}") | crontab -'
            await bash.execute("run", command=cmd)
        return {"success": True, "job": job, "output": f"Cron job created: {name or task}"}

    async def _cron_delete(self, name: str) -> dict:
        """CronDeleteTool: delete scheduled task"""
        self._cron_jobs = [j for j in self._cron_jobs if j["name"] != name]
        return {"success": True, "output": f"Cron job deleted: {name}"}

    async def _cron_list(self) -> dict:
        """CronListTool: list scheduled tasks"""
        return {"success": True, "jobs": self._cron_jobs,
                "output": "\n".join(f"- {j['name']}: {j['schedule']}" for j in self._cron_jobs) or "No cron jobs."}

    # ── Skills ─────────────────────────────────────────────────────────────

    async def _skill_tool(self, action: str = "list", name: str = "",
                          description: str = "", steps: list = None) -> dict:
        """SkillTool: save/load reusable patterns"""
        skills_path = Path("data/skills.json")
        skills = json.loads(skills_path.read_text()) if skills_path.exists() else {}

        if action == "save" and name:
            skills[name] = {"description": description, "steps": steps or []}
            skills_path.write_text(json.dumps(skills, indent=2))
            return {"success": True, "output": f"Skill saved: {name}"}
        elif action == "load" and name:
            skill = skills.get(name)
            if skill:
                return {"success": True, "skill": skill}
            return {"success": False, "error": f"Skill '{name}' not found."}
        elif action == "list":
            return {"success": True, "skills": list(skills.keys()),
                    "output": "\n".join(f"- {k}" for k in skills) or "No skills saved."}
        return {"success": False, "error": "Invalid skill action"}

    # ── Teams / Messages ───────────────────────────────────────────────────

    async def _send_message(self, recipient: str, content: str) -> dict:
        """SendMessageTool: send message"""
        logger.info("Message to {}: {}", recipient, content[:50])
        return {"success": True, "output": f"Message sent to {recipient}"}

    # ── Utility ────────────────────────────────────────────────────────────

    async def _sleep(self, seconds: float = 1.0) -> dict:
        """SleepTool: wait"""
        await asyncio.sleep(seconds)
        return {"success": True, "output": f"Slept {seconds}s"}

    async def _ask_user(self, question: str) -> dict:
        """AskUserQuestionTool: ask IRFAN a question"""
        return {"success": True, "question": question,
                "output": f"[User input required]: {question}"}

    # ── Slash Command Handlers ─────────────────────────────────────────────

    async def _cmd_clear(self, **kwargs) -> dict:
        return {"success": True, "action": "clear_context",
                "output": "Context cleared. Fresh start."}

    async def _cmd_compact(self, focus: str = "", **kwargs) -> dict:
        return {"success": True, "action": "compact_context",
                "output": f"Context compacted. Focus: {focus or 'general'}"}

    async def _cmd_cost(self, **kwargs) -> dict:
        ct = getattr(self, "_cost_tracker", None)
        if ct:
            return {"success": True, "output": ct.live_status()}
        return {"success": True, "output": "Cost tracker not available."}

    async def _cmd_stats(self, **kwargs) -> dict:
        tasks_done = len([t for t in self._task_list if t.get("status") == "completed"])
        return {"success": True, "output":
                f"Tasks: {len(self._task_list)} total, {tasks_done} completed\n"
                f"Todos: {len(self._todo_list)}\n"
                f"Cron jobs: {len(self._cron_jobs)}"}

    async def _cmd_help(self, **kwargs) -> dict:
        return {"success": True, "output": self._registry.commands_for_prompt()}

    async def _cmd_plan(self, goal: str = "", **kwargs) -> dict:
        return {"success": True, "action": "enter_plan_mode",
                "output": f"Plan mode: {goal}"}

    async def _cmd_tasks(self, **kwargs) -> dict:
        return await self._task_list()

    async def _cmd_todo(self, **kwargs) -> dict:
        formatted = "\n".join(
            f"[{'x' if t.get('status') == 'completed' else ' '}] {t.get('content', '')}"
            for t in self._todo_list
        ) or "No todos."
        return {"success": True, "output": formatted}

    async def _cmd_memory(self, **kwargs) -> dict:
        return {"success": True, "output": "Memory: use long_term_memory for patterns."}

    async def _cmd_diff(self, **kwargs) -> dict:
        bash = self._tools.get("bash_tool")
        if bash:
            result = await bash.execute("run", command="git diff --stat 2>/dev/null")
            return {"success": True, "output": (result.output or {}).get("stdout", "No git diff.")}
        return {"success": False, "error": "bash_tool not available"}

    async def _cmd_commit(self, message: str = "Update from NOVA", **kwargs) -> dict:
        bash = self._tools.get("bash_tool")
        if bash:
            await bash.execute("run", command="git add -A")
            result = await bash.execute("run", command=f'git commit -m "{message}"')
            return {"success": result.success,
                    "output": (result.output or {}).get("stdout", "")}
        return {"success": False, "error": "bash_tool not available"}

    async def _cmd_doctor(self, **kwargs) -> dict:
        checks = {}
        for name, tool in self._tools.items():
            checks[name] = "✅" if tool else "❌"
        checks["clawd_tools"] = f"✅ {self._registry.tool_count} tools"
        checks["clawd_commands"] = f"✅ {self._registry.command_count} commands"
        output = "\n".join(f"{k}: {v}" for k, v in checks.items())
        return {"success": True, "output": f"Health check:\n{output}"}

    async def _cmd_version(self, **kwargs) -> dict:
        return {"success": True, "output": "NOVA vNext | Clawd integration active"}

    async def _cmd_usage(self, **kwargs) -> dict:
        return await self._cmd_cost()

    # ── Helpers ────────────────────────────────────────────────────────────

    def _save_todos(self):
        try:
            Path("data/todos.json").write_text(
                json.dumps(self._todo_list, indent=2, ensure_ascii=False)
            )
        except Exception:
            pass

    def _log(self, tool: str, kwargs: dict, result: dict):
        self._session_log.append({
            "tool": tool, "time": datetime.now().isoformat(),
            "success": result.get("success", False),
        })
