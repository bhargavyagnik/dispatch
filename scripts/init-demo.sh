#!/bin/sh
set -eu
cd "$(dirname "$0")/../demo_repo"
if [ ! -e .git ]; then git init -b main; fi
if ! git rev-parse --verify HEAD >/dev/null 2>&1; then
  git add pricing.py test_pricing.py
  git -c user.name=Dispatch -c user.email=demo@localhost commit -m 'Seed failing discount test'
fi
