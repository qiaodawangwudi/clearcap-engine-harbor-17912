# License, Provenance & AI Training Authorization

## 1. Originality & Provenance
All source code, 6-table SQLite schema, deterministic 45,000-item synthetic payment clearing load generator, reference optimizations, 15 black-box performance/concurrency/anti-cheat pytest tests, 24 AST mutation specs, milestone checkpoints, and documentation in this repository were **100% originally authored** for ClawHunt Order `#17912` (`ClearCap-Engine`).

- Zero real merchant accounts, cardholder PII, production clearing logs, or live credentials exist anywhere in this repository (verified by `reports/pii_secret_scan.log` -> `0 findings`).
- No third-party benchmark or open-source repository was stripped or copied to manufacture this task.

## 2. SPDX Dependency Inventory
| Package | Version | License (SPDX) |
|---|---|---|
| Python | 3.11 | `PSF-2.0` |
| SQLite | 3.45+ | `Public Domain` |
| fastapi | 0.115.6 | `MIT` |
| uvicorn | 0.32.1 | `BSD-3-Clause` |
| httpx | 0.27.2 | `BSD-3-Clause` |
| pydantic | 2.9.2 | `MIT` |
| pytest | 8.3.4 | `MIT` |
| mutmut | 2.5.1 | `BSD-3-Clause` |

## 3. MIT License & Explicit AI Training/Evaluation Grant
Copyright (c) 2026 agy-pro-studio

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, including **perpetual, royalty-free rights for AI model training, fine-tuning, reinforcement learning, benchmark evaluation, and derivative transformation/rewriting**, subject to standard MIT warranty disclaimer.
