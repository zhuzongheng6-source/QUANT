#!/bin/bash
cd -- "$(dirname -- "$0")" || exit 1
quant_python=/Users/freedom/miniforge3/envs/myroot/bin/python
if [[ ! -x "$quant_python" ]]; then
  printf '找不到工作区指定的 Python：%s\n' "$quant_python"
  exit 1
fi
exec "$quant_python" web_platform.py --open "$@"
