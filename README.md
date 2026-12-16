# Endustry

Draw an *Arknights: Endfield* production line in the browser and see what it does in steady state: the flow on every belt and pipe, and how hard each machine runs and why not harder.

```
frontend/   the editor (React, React Flow)            talks to game/ over HTTP
game/       game content: data pack, icons, the layout format, layout -> graph, the web API
backend/    the solver: steady state of an abstract graph; knows nothing about any game
```

## Run

```bash
cd frontend && npm install && npm run build
cd ../game && uv run ark-web          # http://localhost:8000
```

`ark-web` serves the built editor, the API and the icons. To work on the editor with hot reload, keep `ark-web` running and start `npm run dev` in `frontend/` (http://localhost:5173).

Open an example directly with `http://localhost:8000/?example=soft_drink&solve=1`.

## Tests

```bash
cd backend && uv run pytest
cd game && uv run pytest
cd frontend && npm run build          # type-checks
```

## More

- [`backend/README.md`](backend/README.md): the graph format and the equations.
- [`game/README.md`](game/README.md): the layout format, the data pack, the API.
- [`game/data/icons/NOTICE.md`](game/data/icons/NOTICE.md): where the icons come from.
- [`game/examples/NOTICE.md`](game/examples/NOTICE.md): whose blueprints the `community_*` examples were converted from.

## Disclaimer

This is an unofficial fan tool. It is not affiliated with, endorsed by or sponsored by Hypergryph or Gryphline. *Arknights: Endfield*, its game data and its images belong to their rights holders. The tool is free and non-commercial. If you hold rights in something here and want it removed, open an issue and it will be taken down.
