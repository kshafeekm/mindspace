"""Operating Windows: the counterparts of tools/mac_*.py, with the same functions (see tools/desktop.py).

  api        plain Win32 calls (windows, input, clipboard, Recycle Bin), nothing else
  com        a thread for each COM service, so a stuck app can't freeze Mindspace
  ui         reads and operates windows through UI Automation, what screen readers use
  hands      mouse, keyboard and the guard
  screen     screenshots
  system     starting apps, opening files, finding files
  organizer  calendar, tasks and mail drafts through Outlook
  speech     the voices built into Windows
  readings   processor name and graphics card
"""
