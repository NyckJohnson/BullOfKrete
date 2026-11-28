# GUI packaging

## Idea

ship the GUI with bull — an optional extra (bullofkrete[gui]) that adds the backend's dependencies (FastAPI, uvicorn), and a build step that runs the react_web frontend's build and copies its static files into the wheel; settles how parts outside src/bull are packaged and released before gui-app depends on it

## Discussion notes

## Agreed scope
