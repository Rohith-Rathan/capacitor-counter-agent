@echo off
rem Opens labelme on training\box_seg\raw with the two allowed labels (autosave is labelme's default).
cd /d "%~dp0"
if not exist "box_seg\raw" mkdir "box_seg\raw"
".annotate-venv\Scripts\labelme.exe" "box_seg\raw" --labels capacitor_body,packing_box --validate-label exact
