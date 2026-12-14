# Harbor Approach

A small top-down 2D boat-docking game. Goal: bring the boat into the marked berth, nearly stopped and facing into it. This is intentionally a teaching game, not a full boat simulator.

## Run locally

From the repository root:

```bash
python3 -m http.server 8000 --directory harbor-docking
```

Visit http://localhost:8000. The renderer and simulation use local files and the browser canvas; no WebGL, build step, network font, or install is required.

## Controls

- Hold the **FORWARD** button for a short burst to accelerate toward the berth.
- Hold **REVERSE** to brake/reverse. Release at any time; drag and water current still affect the boat.
- Hold **LEFT/RIGHT** to steer while moving. The throttle slider sets engine power.
- Keyboard: Up/Down thrust; Left/Right steer. Buttons are also usable with touch.
- Dock when the button becomes active; reset or select a scenario to restart.

## What is simulated

Water-fixed coordinates use metres and seconds. A 9 m, 18,000 kg boat has forward/reverse thrust, quadratic-ish linear drag relative to water, lateral water resistance, rudder yaw torque, yaw damping, fixed-step RK4 dynamics, finite fuel, and rectangular pier collision geometry. Each practice scenario has a constant planar water current. The painted boat length and channel are drawn to the same local metre scale. Docking requires range ≤1.25 m, speed ≤0.25 m/s, heading within 8° of berth alignment, and turn rate ≤1.5°/s.

The model omits waves, wind, rope/mooring forces, detailed propeller/rudder hydrodynamics, changing current, collision rebound, and real vessel-specific handling. It is not suitable for real navigation or training.

## Tests

Node.js 18+ built-in tests, no dependencies:

```bash
node --test harbor-docking/tests/*.test.mjs
```

Tests cover deterministic scenarios, forward/reverse thrust, steering and current, docking gates, fixed-step determinism and pier collisions.
