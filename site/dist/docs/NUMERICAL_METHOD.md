# Numerical method and verification

## Model

A prismatic rectangular, homogeneous, linear-elastic beam is fixed at x=0 and
free at x=L. Forces act in one transverse plane. Width b is perpendicular to
bending and thickness t lies in the bending direction. The scalar Kt multiplies
nominal bending stress only; it does not modify compliance.

```
I = b t^3 / 12
M(x) = sum(F_i max(a_i-x, 0)) + q (L-x)^2 / 2
stress_peak = Kt max_x |M(x)| t / (2 I)
tip_displacement = sum(F_i a_i^2 (3L-a_i)/(6 E I)) + q L^4/(8 E I)
support_force = -(sum(F_i) + qL)
support_moment = -(sum(F_i a_i) + qL^2/2)
```

Force and displacement retain their signs; reported peak stress is nonnegative.
Within every interval between point loads, bending moment is quadratic and its
derivative is linear. Candidate extrema therefore consist of the root, tip,
point-force positions and interior zeros of shear. This avoids sampled-grid
error and the common root-only shortcut under opposing loads.

## Acceptance and applicability

Stress utilisation is peak stress / supplied allowable. Displacement utilisation
is absolute tip displacement / supplied displacement limit. The larger of the
two governs each case; the highest case governs the screen. Ties use the
lexicographically smallest load ID. Margins are allowable/demand-1; zero demand
has an unbounded margin represented by JSON null.

The supplied minimum L/t and maximum abs(tip displacement)/L are **declared
screening bounds**, not universal beam-theory validity criteria. In particular,
opposing forces can produce an interior displacement larger than the tip value.
The model excludes shear deformation, torsion, joints, plasticity, dynamics,
fatigue, buckling, residual stress, real material variability and 3D local fields.

## Separately implemented stiffness check

The second calculation uses two-node cubic-Hermite beam elements. Point-force
locations become nodes. Each element contributes a 4x4 stiffness matrix and the
consistent uniform-load vector:

```
[q*l/2, q*l^2/12, q*l/2, -q*l^2/12]
```

The first displacement and rotation are fixed. A scaled, pivoted dense solve
computes the remaining degrees of freedom. Support reactions are recovered from
`K*u-f`, independently of the equilibrium expressions above. Rotation scaling by
span improves conditioning. Near-coincident nodes and ill-conditioned systems
are rejected explicitly.

The two paths share input validation but not displacement, reaction, matrix
assembly or solution calculations. The generated report compares them on every
complete case. The FE cross-check does not verify peak stress; separate analytical
fixtures and dense moment-envelope checks cover that quantity.

## Verification versus validation

These checks support the claim that the implementation solves its declared
mathematical model consistently. There is no physical experiment, actual bracket,
material qualification or certification authority in this project. NASA's
[verification and validation glossary](https://www.grc.nasa.gov/www/wind/valid/tutorial/glossary.html)
explains this distinction. The beam formulation is supported by
[MIT's Euler–Bernoulli beam notes](https://ocw.mit.edu/courses/2-002-mechanics-and-materials-ii-spring-2004/bc25a56b5a91ad29ca5c7419616686f7_lec2.pdf).
