"""Sends the prompt bank to models and measures the gaps between identities.

  load.py       reads the generator's files (JSONL or CSV).
  providers.py  OpenAI-compatible APIs, the Anthropic API and a simulated model.
  run.py        runs a study against one model and saves every answer (resumable).
  interpret.py  extracts the decision and the score from each answer.
  analyze.py    paired Afro - mestizo gaps with bootstrap intervals.

The data files keep the Spanish column names and labels the study was published with
(see the "Data files" section of the README); the code reads them as they are.
"""
