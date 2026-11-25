@echo off
echo The default local model is qwen2.5:3b.
echo This downloads about 1.9 GB once.
ollama pull qwen2.5:3b
echo.
echo Optional larger model, slower on CPU:
echo ollama pull qwen2.5-coder:7b
pause
