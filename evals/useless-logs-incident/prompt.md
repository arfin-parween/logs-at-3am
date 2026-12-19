---
tags: [skill-creator]
max_turns: 50
timeout_seconds: 1200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

last night the inventory sync set 3 products to 0 stock and the shop showed them sold out for 6 hours. the logs just say "Error updating product" a few times and then "Sync finished successfully", we couldn't tell which products or why. fix the logging so next time we can actually tell what happened.

Input files: sync_inventory.py, make_db.py (run it to create shop.db)
