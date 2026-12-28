# autocad-py-mcp

MCP-коннектор для открытого AutoCAD с одним инструментом `run_python`. Агент пишет один скрипт, который считает геометрию
на **numpy** и **shapely**, чертит через COM и сразу проверяет результат, вместо отдельного вызова на каждую линию.

*English: an MCP server with a single `run_python` tool. One script computes with numpy/shapely and draws in the open AutoCAD through COM. Each call is one undo group.*

## Установка через агента

Вставьте в Claude Code или Codex:

```text
Скачай https://github.com/moonfriendlvsu/autocad-py-mcp и установи по README.
Создай .venv и поставь библиотеки туда. Проверь, что стоит полный AutoCAD, а не LT.
Подключи только для папки, где я работаю с этой программой: спроси, какая. Ничего существующего не затирай, перед правкой настроек сделай копию.
В конце проверь, что коннектор отвечает, и напиши, что мне нужно сделать руками.
```

Поставить сразу все коннекторы (SketchUp, AutoCAD, 3ds Max, Blender, Revit): [INSTALL_ALL.md](https://github.com/moonfriendlvsu/sketchup-mcp/blob/main/INSTALL_ALL.md).

## Что нужно

Windows и AutoCAD с поддержкой COM (LT не подойдёт), Python 3.13. Проверялось с AutoCAD 2026.

## Установка

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
```

Claude Code:

```powershell
claude mcp add autocad-py -- "C:/path/to/autocad-py-mcp/.venv/Scripts/python.exe" "C:/path/to/autocad-py-mcp/server.py"
```

Codex, файл `config.toml`:

```toml
[mcp_servers.autocad-py]
command = "C:/path/to/autocad-py-mcp/.venv/Scripts/python.exe"
args = ["C:/path/to/autocad-py-mcp/server.py"]
```

numpy, shapely, ezdxf и PyMuPDF ставятся в `.venv` сервера, в AutoCAD ничего добавлять не нужно.

## Как пользоваться

Откройте чертёж в AutoCAD, затем попросите агента. `run_python` с кодом `help()` показывает готовые помощники:

```python
wall = Polygon([(0, 0), (4000, 0), (4000, 200), (0, 200)])
pline(list(wall.exterior.coords)[:-1], closed=True, layer="WALLS")
result = {"area_m2": wall.area / 1e6}
```

Советы для инструкций агенту:

- Перед правкой проверяй `doc.Name`: скрипт работает с активным чертежом.
- Не закрывай активный чертёж внутри скрипта: вызов закончится ошибкой, хотя действие выполнено.
- Чертёж PDF обводи по векторам из PDF (PyMuPDF), а не на глаз.
- После перезапуска AutoCAD переподключи сервер.

## Что хорошо добавить

- [U-C4N/Autocad-MCP](https://github.com/U-C4N/Autocad-MCP) (`autocad-mcp-pro`, MIT) — готовые инструменты: снимки, размеры, штриховки, листы, печать.
- [Haruhi764/OmniCAD-Skill](https://github.com/Haruhi764/OmniCAD-Skill) (MIT) — навык и проверка 2D-чертежей.
- [sketchup-mcp](https://github.com/moonfriendlvsu/sketchup-mcp) — если план переносится из SketchUp.

## Безопасность

`run_python` выполняет **любой код Python** с вашими правами. Подключайте только агентов, которым доверяете, и работайте на копии чертежа.

Лицензия MIT. Чужой код перечислен в [THIRD_PARTY.md](THIRD_PARTY.md).
