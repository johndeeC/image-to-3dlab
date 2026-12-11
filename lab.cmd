@echo off
rem Start the lab on Windows: lab   (Ctrl+C stops it; run lab again to restart)
rem   lab mcp      runs the MCP server an agent (Claude Code, Codex, ...) connects to
rem   lab helper   makes this PC a helper for a studio on the same Wi-Fi (docs\helper.md);
rem                lab helper pair first, with the key the studio shows
rem Same as ./lab on Mac and Linux.
cd /d "%~dp0"
if /i "%~1"=="mcp" (
  ".venv\Scripts\python.exe" -m image_to_3dlab.mcp_server %2 %3 %4 %5 %6 %7 %8 %9
  exit /b
)
if /i "%~1"=="helper" (
  ".venv\Scripts\python.exe" -m image_to_3dlab.helper_worker %2 %3 %4 %5 %6 %7 %8 %9
  exit /b
)
".venv\Scripts\python.exe" viewer\serve.py --auto %*
