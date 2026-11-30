# Anchored Fingerprints: privacy-preserving duplicate-financing detection for tokenized invoices

Code and data for the paper *"Anchored Fingerprints: Privacy-Preserving Duplicate-Financing
Detection for Tokenized Invoices"* by Kamila Tokubayeva (Nazarbayev University).

Every number, table and figure in the paper is produced by the scripts in this repository.
The paper itself is submitted separately; `src/experiments/paper_numbers.py` writes every
number and table it reports to `paper/generated/*.tex`.

## Layout

```
src/
  anchordedup/      library: fingerprints, OPRF (libsodium), registry, data generator
  experiments/      generate_data, run_all, dictionary_attack, paper_numbers, common
  contracts/        Foundry project: AnchoredInvoiceToken.sol, tests, gas test, deploy script
data/               synthetic_book.csv (generated from a fixed seed) + README describing it
results/            CSV/JSON outputs; environment.json records versions, seeds, data hash, date
figures/            figures, produced only by src/experiments/run_all.py
notebooks/          analysis.ipynb: reads results/ for exploration and sanity checks
tests/              Python unit tests
Makefile            one-command reproduction on Linux/macOS (Git Bash on Windows)
requirements.txt    exact Python package versions
```

## Prerequisites

| Tool | Version used | Needed for |
|---|---|---|
| Python | 3.14.10 (3.11 or newer works) | everything |
| numpy, pandas, matplotlib | pinned in `requirements.txt` | experiments, figures |
| libsodium (system library) | 1.0.20 (any >= 1.0.18) | the OPRF |
| Foundry (forge) | any recent version | contract tests and the gas table |

**libsodium**

* Ubuntu/Debian: `sudo apt-get install libsodium23`
* macOS: `brew install libsodium`
* Windows: download `libsodium-1.0.20-stable-msvc.zip` from
  <https://download.libsodium.org/libsodium/releases/>, take
  `x64\Release\v143\dynamic\libsodium.dll` and copy it to e.g. `C:\libsodium\libsodium.dll`.
  Then tell the code where it is with the `ANCHORDEDUP_LIBSODIUM` variable (see below).

**Foundry**: in a bash shell (Git Bash on Windows) run
`curl -L https://foundry.paradigm.xyz | bash`, open a new shell, then run `foundryup`.

## Reproduce the results

### Windows (PowerShell)

```powershell
git clone https://github.com/K-606/rwa-oracle-problem.git
cd rwa-oracle-problem
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

$env:ANCHORDEDUP_LIBSODIUM = "C:\libsodium\libsodium.dll"
$env:PYTHONPATH = "src"

python -m experiments.generate_data        # data/synthetic_book.csv (seed 7)
python -m unittest discover -s tests -t .  # 18 tests
python -m experiments.run_all              # results/*.csv, figures/*.pdf  (~1 min)
python -m experiments.dictionary_attack    # results/e6_dictionary.json
python -m experiments.paper_numbers        # paper/generated/*.tex
```

Contracts and gas, in **Git Bash** from the repository folder:

```bash
cd src/contracts
forge install --no-git foundry-rs/forge-std@v1.9.4
forge install --no-git OpenZeppelin/openzeppelin-contracts@v5.1.0
forge build
forge test -vv                                   # 17 contract tests + gas test
forge test --match-contract GasTest
cp gas-results/gas.csv ../../results/gas.csv
```

Then run `python -m experiments.paper_numbers` again (PowerShell) so the gas table is
regenerated. If your Foundry version rejects `--no-git`, run the two `forge install`
commands without it.

### Linux / macOS

```bash
git clone https://github.com/K-606/rwa-oracle-problem.git
cd rwa-oracle-problem
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

make            # data -> tests -> experiments -> paper numbers (paper/generated/*.tex)
make gas        # Foundry: installs forge-std v1.9.4 + OpenZeppelin v5.1.0, writes results/gas.csv
make numbers    # regenerate the paper numbers including gas
```

`make contracts-test` runs `forge build` and `forge test`.

### What reproduces exactly and what does not

* The data set and the detection, false-positive, split, probing and dictionary-attack
  results are deterministic (fixed seeds, listed in `src/experiments/common.py`).
* Timings (OPRF cost, dictionary-attack seconds) depend on the machine.
* Gas depends on the compiler settings, which are pinned in `src/contracts/foundry.toml`.

## Reused code and licences

| Component | Licence | Used for |
|---|---|---|
| [libsodium](https://libsodium.org) | ISC | every group operation of the OPRF (ristretto255) |
| [OpenZeppelin Contracts](https://github.com/OpenZeppelin/openzeppelin-contracts) v5.1.0 | MIT | ERC-721, Ownable, ReentrancyGuard, EIP-712, ECDSA |
| [forge-std](https://github.com/foundry-rs/forge-std) v1.9.4 | MIT / Apache-2.0 | contract tests |
| numpy, pandas, matplotlib | BSD-3 / PSF-based | analysis and plots |

The fingerprint schemes, registry, exposure check, data generator, experiments and the
token's mint/challenge/slash logic are my own. No cryptographic primitive is implemented in
this repository. OpenZeppelin and forge-std are not committed; the steps above install them
into `src/contracts/lib/`.

## Optional: testnet deployment

Not needed to reproduce the paper.

```bash
cd src/contracts
export SEPOLIA_RPC_URL=...  PRIVATE_KEY=0x...
forge script script/Deploy.s.sol --rpc-url sepolia --broadcast
```

## Licence

MIT, see `LICENSE`.
