import json
from pathlib import Path

class ClawdTools:
    def __init__(self, computer):
        self.computer = computer
        # Clawd Code-এর স্ন্যাপশট পাথ নির্ধারণ
        self.snapshot_path = Path("/home/ubuntu/claw-code/claw-code-main/src/reference_data/tools_snapshot.json")
        self._tools = self._load_tools()

    def _load_tools(self):
        try:
            if self.snapshot_path.exists():
                with open(self.snapshot_path, 'r') as f:
                    return json.load(f)
            return []
        except Exception:
            return []

    def list_tools(self):
        """
        Lists all available mirrored tools from Clawd Code.
        """
        return [t['name'] for t in self._tools]

    def execute(self, tool_name, payload=""):
        """
        Executes a mirrored tool from Clawd Code with the given payload.
        """
        tool = next((t for t in self._tools if t['name'].lower() == tool_name.lower()), None)
        if not tool:
            return f"Error: Tool '{tool_name}' not found in Clawd Code mirrored tools."
        
        # এখানে আমরা Clawd Code-এর execute_tool লজিক সিমুলেট করছি
        return f"Executed Clawd Tool: {tool['name']} (Source: {tool['source_hint']}) with payload: {payload}"

    def get_info(self, tool_name):
        """
        Gets responsibility and source information for a specific Clawd tool.
        """
        tool = next((t for t in self._tools if t['name'].lower() == tool_name.lower()), None)
        if tool:
            return f"Tool: {tool['name']}\nResponsibility: {tool['responsibility']}\nSource: {tool['source_hint']}"
        return f"Error: Tool '{tool_name}' not found."
