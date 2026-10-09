## 1. Research Area

My research lies at the intersection of theoretical quantum information, quantum cryptography, quantum foundations, and discrete mathematics. Its central theme is understanding how observable behaviour can certify an underlying quantum structure.

**My current priority is group representation theory applied to self-testing.** I am interested in how approximate relations between measurement operators can identify quantum observables and support the extraction of a certified quantum subsystem. I am currently studying *Classical Verification of Quantum Computation with Quasilinear Resources, from Compiled Nonlocal Games*, by Finn Holler and Anand Natarajan, to understand its mathematical techniques and their potential relevance to my research.

My main cryptographic project concerns **blind and verifiable remote state preparation with a classical client**, particularly through VFactory. The objective is to prepare and certify computational-basis states and eight equatorial qubit states using classical communication with an untrusted quantum server. The long-term goal is a composably secure primitive for blind and verifiable delegated quantum computation under assumptions such as Learning With Errors.

My current work focuses on QRAC-based rigidity arguments: using computational blindness and near-optimal test scores to constrain the server’s observables, establish approximate anticommutation, and ultimately extract a logical qubit.

A complementary research direction concerns **discrete and dynamic contextuality**. I study integer-valued empirical models, their decomposition into generators, and the representation of partial observations through residual automata. This introduces open generators, completion deficits, interruption profiles, and constraints on explanatory trajectories.

## 2. Research Questions

**Algebraic rigidity and representation theory**

- How can near-optimal QRAC or nonlocal-game scores certify approximate algebraic relations between observables?
- How can computational blindness turn a violation of those relations into an efficient distinguishing advantage?
- When do the certified relations define an approximate group representation?
- Which stability theorems apply in the state-dependent norms used in self-testing?
- How do irreducible representations, central phases, and multiplicity spaces determine the quantum structure that can be certified?
- Which additional tests select the intended representation among other admissible representations?

**Extraction and certification**

- How can approximate anticommutation yield a common extraction isometry for several observables and preparation families?
- When is this isometry efficiently implementable?
- What additional guarantees turn operator self-testing into state certification?
- How should complex-conjugation ambiguities and auxiliary systems be handled?
- How can these techniques scale from a single logical qubit to many qubits with controlled robustness?

**Cryptographic security**

- Which self-testing guarantees survive the compilation of nonlocal games into protocols with one computationally bounded prover?
- Can representation-theoretic techniques be adapted to VFactory’s access model and ideal resource?
- How can rigidity support a composable-security simulator?
- How should proofs account for nonuniform label probabilities, invalid preparations, aborts, and conditioning on acceptance?
- How can test statistics constrain an output round against an adaptive server with quantum memory?

**Discrete and dynamic contextuality**

- What information do integer counts retain beyond normalized probability tables?
- How do compatible counts decompose into elementary generators?
- How are integer contextual deficits related to the contextual fraction and possible integrality gaps?
- Which constraints on residual processes or interruption profiles distinguish local, quantum, and post-quantum correlations?
- Can identical final observations admit different explanatory histories or completion costs?
- When can compatible local process descriptions be lifted to a common global explanation?

## 3. Mathematical Context

**Quantum operators and devices.** My work uses density operators, quantum channels, instruments, POVMs, projective dilations, and subnormalized states that retain branch probabilities. Binary projective measurements define Hermitian reflections satisfying \(X_0^2=X_1^2=I\). A central quantity is

\[
O=\frac12(X_0X_1+X_1X_0),
\qquad
\eta=\operatorname{Tr}(O^2\rho).
\]

This measures the anticommutation defect on the state \(\rho\). Relevant tools include state-dependent Hilbert–Schmidt norms, trace distance, operator norms, Jordan’s lemma, Naimark dilation, spectral calculus, and sequential measurements with Lüders updates.

**Group representation theory.** My current learning focus includes unitary and projective representations, central extensions, irreducible representations, characters, regular representations, and multiplicity spaces. Particularly relevant objects are the Pauli and Heisenberg–Weyl groups, the extended Pauli group, and Clifford algebras. Representation stability, Gowers–Hatami-type arguments, and efficient quantum Fourier transforms are important tools for understanding extraction.

**Cryptography and composition.** The framework includes LWE, trapdoor constructions, computational indistinguishability against quantum adversaries, quantum homomorphic encryption, and compiled nonlocal games. Composable security involves explicit real and ideal resources, distinguishers, simulators, and access assumptions, including coherent access to circuits and measurement-buffer interfaces.

**Contextuality and discrete mathematics.** My complementary work draws on sheaf-theoretic contextuality, global sections, the contextual fraction, affine semigroups, Hilbert bases, integer decompositions, Bell polytopes, and Ehrhart theory. Its dynamic formulation uses residual automata, open generators, synchronization constraints, and categories of explanatory paths. Computational methods include the NPA hierarchy, semidefinite relaxations, integer optimization, CP-SAT, and flow formulations.
