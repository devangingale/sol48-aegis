import rasterio
import numpy as np
import matplotlib.pyplot as plt
import heapq
import math

# -----------------------------------
# SETTINGS
# -----------------------------------

slope_file = "slope_jezero.tif"

# Size of test area
SIZE = 500


# -----------------------------------
# READ SLOPE
# -----------------------------------

with rasterio.open(slope_file) as src:

    slope = src.read(1).astype(float)

    profile = src.profile

    nodata = src.nodata

    if nodata is not None:
        slope[slope == nodata] = np.nan


# -----------------------------------
# CROP TEST AREA
# -----------------------------------

slope = slope[:SIZE, :SIZE]

print("Route planning area:", slope.shape)


# -----------------------------------
# CREATE TRAVERSABILITY
# -----------------------------------

traversability = np.full(slope.shape, np.nan)

traversability[(slope >= 0) & (slope < 5)] = 100
traversability[(slope >= 5) & (slope < 15)] = 70
traversability[(slope >= 15) & (slope < 20)] = 30
traversability[slope >= 20] = 0


# -----------------------------------
# CREATE COST MAP
# -----------------------------------

cost = np.full(slope.shape, np.inf)

cost[(slope >= 0) & (slope < 5)] = 1
cost[(slope >= 5) & (slope < 15)] = 2
cost[(slope >= 15) & (slope < 20)] = 5

# >20° remains infinity
# meaning blocked


# -----------------------------------
# A* FUNCTION
# -----------------------------------

def astar(cost, start, goal):

    rows, cols = cost.shape

    open_set = []

    heapq.heappush(
        open_set,
        (0, start)
    )

    came_from = {}

    g_score = {
        start: 0
    }

    def heuristic(a, b):

        return math.sqrt(
            (a[0] - b[0]) ** 2 +
            (a[1] - b[1]) ** 2
        )

    while open_set:

        _, current = heapq.heappop(open_set)

        # Goal reached
        if current == goal:
            path = []

            while current in came_from:
                path.append(current)
                current = came_from[current]

            path.append(start)

            path.reverse()

            return path

        row, col = current

        # 8 possible movement directions
        neighbors = [
            (-1, -1),
            (-1, 0),
            (-1, 1),
            (0, -1),
            (0, 1),
            (1, -1),
            (1, 0),
            (1, 1)
        ]

        for dr, dc in neighbors:

            nr = row + dr
            nc = col + dc

            # Outside map
            if nr < 0 or nr >= rows:
                continue

            if nc < 0 or nc >= cols:
                continue

            # Unwalkable terrain
            if not np.isfinite(cost[nr, nc]):
                continue

            neighbor = (nr, nc)

            # Diagonal movement costs slightly more
            movement_cost = math.sqrt(
                dr * dr + dc * dc
            )

            tentative_g = (
                g_score[current]
                + cost[nr, nc] * movement_cost
            )

            if tentative_g < g_score.get(
                neighbor,
                float("inf")
            ):

                came_from[neighbor] = current

                g_score[neighbor] = tentative_g

                f_score = (
                    tentative_g
                    + heuristic(neighbor, goal)
                )

                heapq.heappush(
                    open_set,
                    (f_score, neighbor)
                )

    return None


# -----------------------------------
# START / DESTINATION
# -----------------------------------

start = (50, 50)

goal = (
    SIZE - 50,
    SIZE - 50
)


# -----------------------------------
# RUN A*
# -----------------------------------

path = astar(
    cost,
    start,
    goal
)


# -----------------------------------
# DISPLAY RESULT
# -----------------------------------

plt.figure(figsize=(10, 8))

plt.imshow(
    traversability,
    vmin=0,
    vmax=100
)

if path:

    path_rows = [p[0] for p in path]
    path_cols = [p[1] for p in path]

    plt.plot(
        path_cols,
        path_rows,
        linewidth=3
    )

    plt.scatter(
        start[1],
        start[0],
        s=100,
        marker="o"
    )

    plt.scatter(
        goal[1],
        goal[0],
        s=100,
        marker="X"
    )

    print("Route found!")
    print("Number of route cells:", len(path))

else:

    print("No route found.")


plt.title("A* Marswalk Route — Jezero Crater")

plt.xlabel("Pixel")
plt.ylabel("Pixel")

plt.show()