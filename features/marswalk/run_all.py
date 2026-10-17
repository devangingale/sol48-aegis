"""One command regenerates every output:   .venv\Scripts\python run_all.py

The CTX DEM, geologic map and priorities are loaded ONCE (backend/context.py) and shared by the phases
that need them, exactly like the API server does.
"""
from backend import dust, export, inventory, routing, science, sun, terrain, validate, visibility
from backend.context import load_appdata


def main():
    print("##### Phase 0 — dataset inventory #####")
    inventory.run()
    print("\n##### Phase 1 — terrain #####")
    terrain.run()
    print("\n##### Phase 2 — validation against rover tilt #####")
    validate.run()
    print("\n##### Phase 5 — dust calendar #####")   # before loading AppData, which reads its output
    dust.run()
    data = load_appdata()
    print("\n##### Phase 3 — route options #####")
    routing.run(data)
    print("\n##### Phase 4 — science stops #####")
    science.run(data)
    print("\n##### Phase 6 — sun and EVA window #####")
    sun.run()
    print("\n##### Phase 7 — radio line of sight #####")
    visibility.run()
    print("\n##### Phase 8 — export for the frontend #####")
    export.run()


if __name__ == "__main__":
    main()
