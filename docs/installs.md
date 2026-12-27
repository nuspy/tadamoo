# Installations

Settings, Installations lists everything TaDaMoo can install (`serve/installs.py`, `serve/web/installs.js`). One button installs a whole function with all its parts; the parts that do not depend on each other go side by side, one that two functions want is installed once, and pressing again after a failure does only what is missing. A tab whose function is not installed shows that button and nothing else, and the setup wizard offers the same list.

| Route | |
|---|---|
| `GET /api/installs` | the functions: parts, sizes, choices (graphics card or processor, models), and the state of what is being installed |
| `POST /api/installs` | `{install: [{id, options}]}` starts them; only from this PC |
| `POST /api/installs/cancel` | `{id}` stops one; what is done stays |

PostgreSQL and MinIO already on the PC, running or not, are found by `tadamoo/local_services.py` from their processes and ports. TaDaMoo's own copies keep their keys before the first start, so a copy left running, or data whose key was lost, is taken up again or kept aside, never deleted.
