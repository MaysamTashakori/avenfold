@echo off
echo [1/3] Building frontend...
cd frontend
call npm install --silent
call npm run build || exit /b 1
cd ..
echo [2/3] Installing build requirements...
pip install -r requirements-build.txt --quiet
echo [3/3] Building executable...
python -m PyInstaller SmartFileOrganizer.spec --noconfirm
echo Done: dist\SmartFileOrganizer.exe
