@echo off
rem Lance Alfred d'un double-clic (Windows).
rem Garde cette fenêtre ouverte pendant que tu utilises Alfred : la fermer, ou faire Ctrl + C, l'arrête.
title Alfred

rem Le dossier du projet, là où se trouve ce fichier.
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Environnement .venv introuvable dans ce dossier : suis d'abord l'installation du README.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" -m alfred

rem En cas d'erreur, la fenêtre reste ouverte pour qu'on puisse lire le message.
if errorlevel 1 pause
