# Closed-form two-handed longsword grasp

Implementation: `armature_core.grasp`; binary writers: `armature_core.grasp_gltf`.
The modules use NumPy/SciPy and pygltflib 1.16.5. They do not import a renderer.

## 1. Bind matrices and skinning

Every bind matrix maps joint-local column vectors into character space:

\[
G_j=\begin{bmatrix}R_j&t_j\\0&1\end{bmatrix},\qquad IBM_j=G_j^{-1}.
\]

At animation sample \(k\), linear blend skinning is

\[
\hat v=\sum_{a=1}^{4}w_a\left(G_{j_a}(k)IBM_{j_a}\right)
\begin{bmatrix}v\\1\end{bmatrix},\qquad
w_a\ge0,\quad\sum_aw_a=1.
\]

`inverse_bind_matrices` inverts in float64. `write_inverse_bind_matrices` flattens each
matrix with `order="F"`, writes float32, reads the BIN payload back, and measures
\(\max|G_jIBM_j-I|\) again. A residual above \(8.6\times10^{-7}\) refuses the write.

For a local +Y bone, bind-relative wrist rotation is not a world-space subtraction. With
\(A=R_{f0}^{T}R_{h0}\),

\[
Q_w=A^TR_f^TR_h.
\]

This is exactly the rotation in the hand node's local animation channel after its bind
rotation is accounted for.

## 2. Double-walled hand binding

### 2.1 The graph that Dual Contouring needs

Triangle edges alone are insufficient. The compiler constructs

\[
\mathcal G=(V,E_{tri}\cup E_{shell}),
\]

where a shell edge \((i,j)\) is admitted only when vertices \(i,j\) belong to different
triangle-connected components and \(\|v_i-v_j\|_2\le6\) mm. The stated 25 mm finger
spacing and 28–45 mm thumb gap cannot satisfy that test. Shell groups are unioned, given
one anatomical label, and assigned averaged weights; after top-4 pruning and float32
conversion their complete JOINTS_0/WEIGHTS_0 rows are identical.

Multi-source Dijkstra over this augmented graph labels palm, thumb, index, middle, ring,
and pinky domains. Every disconnected digit tube receives seeds from its own measured
bone segments. An unseeded or partially paired shell refuses compilation rather than
silently receiving a different deformation field.

### 2.2 No thumb/finger cross-weights

A digit vertex has only this candidate set:

\[
\{hand,digit_0,digit_1,digit_2\}.
\]

No thumb bone is present in a four-finger candidate set, and no four-finger bone is
present in the thumb set. Distal palm vertices use the same nearest-digit chain field as
the adjacent digit, eliminating a separate palm/MCP partition step; proximal palm uses
only the wrist field. At and proximal to the rigid-bracer end of the wrist band, every
digit candidate is explicitly zero. Cross-digit bleed is a structural zero, not a threshold.

The nearest two normalized bone distances are blended only if the bones are adjacent.
For normalized distances \(u_1\le u_2\), gap \(g=u_2-u_1\), and band \(b\),

\[
w_2=\tfrac12S_5(\operatorname{clip}(1-g/b,0,1)),\qquad w_1=1-w_2,
\]

\[
S_5(t)=6t^5-15t^4+10t^3.
\]

At an equal-distance joint boundary the weights are 1/2 and 1/2, so changing which bone
sorts first does not change the result. Non-adjacent candidates never share a vertex.

### 2.3 One wrist field, not two patches

Let the wrist be \(s=0\), with negative \(s\) proximal along the bind forearm. Every palm
and digit group uses the same hand fraction

\[
\alpha(s)=S_5\!\left(\frac{s-s_0}{s_1-s_0}\right),
\qquad w_{forearm}=1-\alpha,\quad w_{hand}=\alpha.
\]

For a digit, \(\alpha\) multiplies only the residual `hand` weight returned by its chain
blend. There is no independent proximal de-bleed mask and distal repartition mask. The
default band is derived from the measured forearm/hand lengths; an explicit measured
`wrist_band_m` can replace it. The rigid forearm region, cuff transition, and distal skin
are consequently one continuous C2 field.

## 3. Anatomical bone frames and cylindrical phalanges

For bind distal direction \(d\) and palmar direction \(p\), the shared digit hinge is

\[
X=\frac{d\times p}{\|d\times p\|},\qquad Y=d,\qquad Z=X\times Y.
\]

A positive local-X rotation carries Y toward palmar +Z. All three phalanges in a digit
use the same flexion reference, so their sculpted rest C-curve does not create unrelated
CMC/MCP/PIP/DIP frames. Measured per-bone overrides remain available for the thumb CMC.

In the grasp target, let \(a\) be the handle centerline toward the pommel and let a finger
bone centerline lie on a cylinder of radius

\[
\rho=r_{handle}+r_{tissue}.
\]

A measured phalanx of chord length \(L\) subtends exactly

\[
\delta=2\arcsin\frac{L}{2\rho}.
\]

Successive target joints are \(q_{i+1}=c+a z_0+\rho(\cos\phi_i\,r+\sin\phi_i\,t)\), with
\(t=a\times r\). Bone lengths come from the measured rest joint positions, which already
include the approximately 20-degree rest curve. The solver does not add another rest
curl on top. A radius-\(r_{tissue}\) inner wall around this centerline lies at the leather
surface rather than inside the handle core.

The thumb CMC is treated separately. For fixed CMC head \(q_0\), metacarpal length \(L_0\),
and chosen cylinder opposition direction \(e(\theta)\), write
\(q_0-c=q_\perp+a z_q\). The cylinder intersection \(q_1=c+a z+\rho e\) satisfies

\[
(z-z_q)^2=L_0^2-\rho^2-\|q_\perp\|^2+2\rho e(\theta)\cdot q_\perp.
\]

To keep the downstream MCP/IP hinges coaxial, the solver selects the perpendicular CMC
intersection \(z=z_q\). Writing \(q_\perp=q_r e_0+q_t(a\times e_0)\), the sphere/cylinder
equation reduces to

\[
q_r\cos\theta+q_t\sin\theta=D,\qquad
D=\frac{\rho^2+\|q_\perp\|^2-L_0^2}{2\rho},
\]

\[
\theta=\operatorname{atan2}(q_t,q_r)\pm
\arccos\frac{D}{\|q_\perp\|}.
\]

The candidate nearest the measured opposition direction is selected. CMC opposition and
placement are exact, the metacarpal is never stretched, and PIP/DIP plus thumb MCP/IP are
asserted to be pure local-X hinges. If \(|D|>\|q_\perp\|\), the palm target must move;
the solver refuses the pose rather than introducing an off-axis distal corkscrew.
Finally, all nonadjacent-digit phalanx capsules receive an exact segment/segment distance
check. Correct handle radius alone is not accepted if two digits intersect one another;
`axial_joint_limits` can additionally enforce the measured crossguard-free interval.

## 4. Bounded two-bone IK and the wrist cone

For shoulder \(s\), wrist target \(w\), lengths \(a,b\), and \(d=\|w-s\|\),

\[
n=\frac{w-s}{d},\qquad
\alpha=\arccos\frac{a^2+d^2-b^2}{2ad}.
\]

On the elbow circle, \(r(\phi)=\cos\phi\,e_1+\sin\phi\,e_2\), where
\(e_1\perp n\) and \(e_2=n\times e_1\):

\[
e=s+a(\cos\alpha\,n+\sin\alpha\,r(\phi)),\qquad
u_{fa}=\frac{w-e}{b}.
\]

Elbow flexion is \(\pi-\angle(s-e,w-e)\). The implementation rejects targets outside the
law-of-cosines domain and outside the requested 20–95 degree flexion interval.

The wrist is then coupled to that same \(\phi\), not solved independently afterward. Put

\[
a_h=A^TY,\qquad b_h=R_h^Tu_{fa}.
\]

A zero-local-Y-twist wrist rotation \(Q_w\) satisfying \(Q_wb_h=a_h\) has axis

\[
m=\frac{Y\times(a_h-b_h)}{\|Y\times(a_h-b_h)\|}.
\]

Project \(a_h,b_h\) into the plane normal to \(m\), obtaining \(\tilde a,\tilde b\).
If \(Q_w^{-1}\) takes \(a_h\) to \(b_h\), its signed angle is

\[
\theta=\operatorname{atan2}(m\cdot(\tilde a\times\tilde b),\tilde a\cdot\tilde b),
\qquad Q_w=R_m(-\theta).
\]

Finally,

\[
R_f=R_hQ_w^TA^T.
\]

Therefore \(R_fY=u_{fa}\) exactly, and swing-twist decomposition of \(Q_w=S T_Y\) has
\(T_Y=I\). A deterministic periodic swivel scan and bounded one-dimensional refinement
select \(\phi\); each candidate's rotations and FK positions remain closed form. The
solver rejects the entire target if the minimum still violates the cone. It never clips
a 71-degree wrist matrix and labels the result valid.

### Measured reach consequence

The supplied arm lengths total \(0.2337+0.2167=0.4504\) m. With a fixed shoulder at
\(y=1.4430\) m, no wrist target below \(y=0.9926\) m is reachable at all. At the requested
minimum 20-degree elbow flexion, maximum shoulder/wrist distance is

\[
d_{20}=\sqrt{a^2+b^2+2ab\cos20^\circ}=0.4435672352\ \mathrm m,
\]

so a vertically lowered wrist must be at least \(y=0.9994327648\) m. Forward or sideways
offset increases that bound. A 0.94 m hilt therefore requires at least 59.43 mm of
shoulder lowering even before forward offset, or a different torso/shoulder anchor.
Yaw-only torso profiling does not remove this geometric requirement.

## 5. Exact common-asset dual-hand lock and FOH inertia

Weapon local +Y points toward the pommel, while \(u\) points toward the tip. With right
and left grip coordinates \(y_r=0.365\), \(y_l=0.475\), and \(L_g=y_l-y_r=0.110\) m,

\[
G_s=\begin{bmatrix}R_s&p_{hilt}-R_s(0,y_r,0)^T\\0&1\end{bmatrix},
\]

\[
p_{left}=G_s(0,y_l,0)^T=p_{hilt}+L_gR_sY=p_{hilt}-L_gu.
\]

The anatomical wrist is placed from a measured palmar contact point; it is not placed at
the cylinder center. `SOCKET_weapon_r` and `SOCKET_pommel_l` occupy the two grip centers.
The right socket drives the common asset, and the audit measures both socket positions.

For pose channel vector \(x\) and input \(u\), blade inertia is

\[
\dot x=A x+B u,\qquad
A=\begin{bmatrix}0&I\\-\omega_n^2I&-2\zeta\omega_nI\end{bmatrix},\quad
B=\begin{bmatrix}0\\\omega_n^2I\end{bmatrix}.
\]

For FOH input \(u(t)=u_k+(u_{k+1}-u_k)t/\Delta t\), one augmented matrix exponential gives

\[
x_{k+1}=\Phi x_k+\Gamma_0u_k+\Gamma_1u_{k+1}.
\]

With \(\omega_n=18.5\) rad/s, \(\zeta=0.78\), and \(\Delta t=1/60\) s, the implementation
computes \(\Phi,\Gamma_0,\Gamma_1\) using `scipy.linalg.expm`. Crucially, the common hilt
trajectory is filtered before either arm solve. Filtering a rendered sword afterward
would reopen the hand/asset/hand chain.

At 60 Hz key samples the sockets share the same asset transform algebraically. LINEAR
quaternion tracks are normalized and independently hemisphere-flipped whenever
\(q_k\cdot q_{k-1}<0\). Between keys, glTF LINEAR is not the continuous second-order ODE;
subsample evaluation requires baking at that subsample rate.

## 6. Pre-render gate

`verify_grip_and_wrist_gates` evaluates the actual top-4 LBS mesh at every supplied frame
and refuses:

- wrist total swing above 25 degrees, flexion/deviation components above 22/20 degrees,
  or axial twist above 2 degrees (the solver itself constructs zero twist);
- elbow flexion outside 20–95 degrees;
- right/left socket lock residual above the explicit tolerance;
- finger/thumb radial distance outside \([r_h-2\text{ mm},r_h+18\text{ mm}]\);
- any nondegenerate triangle edge above 1.45 times its rest length;
- IBM identity residual above \(8.6\times10^{-7}\) or weight-sum residual above
  \(10^{-6}\).

The returned report retains full-precision meters and degrees. The default socket
 tolerance is \(5\times10^{-7}\) m, which rounds to 0.000 mm; this is not a claim that
float32 serialization has exact real-number zero error. Set `lock_tol_m=0.0` for a
bit-exact in-memory comparison.

## 7. Call sequence

```python
from armature_core.grasp import (
    compile_clean_5finger_hands, right_pflug_profile, solve_pflug_sequence,
    solve_cylindrical_fingers, verify_grip_and_wrist_gates,
)
from armature_core.grasp_gltf import save_baked_grasp_glb

# bones_l/bones_r contain measured Bone(head, tail, radius, flexion_axis) records.
left = compile_clean_5finger_hands(V, F, J0, W0, joint_names, bones_l, "l")
right = compile_clean_5finger_hands(V, F, left.J0, left.W0,
                                    joint_names, bones_r, "r")

p_hilt, R_asset = right_pflug_profile(hips_positions,
                                      torso_yaw_deg=18.0*sin_profile)
sequence = solve_pflug_sequence(
    arm_bind_r, arm_bind_l, p_hilt, R_asset,
    palm_contact_bind_r=palm_contact_r,
    palm_contact_bind_l=palm_contact_l,
    palm_radial_asset_r=palm_radial_r,
    palm_radial_asset_l=palm_radial_l)

# Merge sequence['world'] with torso/legs/finger world matrices in joint_names order.
# Keep skin_joint_indices equal to the glTF skin's node-index order, then run the audit.
report = verify_grip_and_wrist_gates(
    V, F, right.J0, right.W0, ibm, world, joint_names,
    skin_joint_indices=skin_joint_indices,
    p_hilt=sequence['grip_centers_r'], p_pommel=sequence['grip_centers_l'],
    handle_radius={'r': 0.0193, 'l': 0.0174},
    contact_vertex_mask={'r': contact_r, 'l': contact_l})
```

`solve_cylindrical_fingers` is run per hand from its solved dynamic hand matrix and the
same asset grip center. `save_baked_grasp_glb` then writes the cleaned skin, IBMs, and
local TRS tracks. The real asset still needs its measured palm contacts and phalanx
landmarks; the numerical examples in this document are not a substitute for that mesh
measurement or for inspecting the resulting close-up render.
