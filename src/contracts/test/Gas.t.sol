// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AnchoredInvoiceToken} from "../src/AnchoredInvoiceToken.sol";
import {InvoiceFixture} from "./InvoiceFixture.sol";

/// Measures the gas of each lifecycle call and writes gas-results/gas.csv,
/// which `make gas` copies to results/gas.csv for the paper.
///
/// Numbers are *execution* gas measured with gasleft() around an external call
/// from the test contract: they exclude the 21,000 intrinsic transaction cost
/// and calldata cost, which a real transaction pays on top.
contract GasTest is InvoiceFixture {
    string constant OUT = "gas-results/gas.csv";

    function _record(string memory op, uint256 used) internal {
        vm.writeLine(OUT, string.concat(op, ",", vm.toString(used)));
    }

    function test_MeasureGas() public {
        vm.writeFile(OUT, "operation,execution_gas\n");

        // mint (first token: cold storage everywhere)
        bytes32[] memory p = _probes("gas-inv-1");
        AnchoredInvoiceToken.MintRequest memory r = _req(p, 1);
        bytes[] memory sigs = _sigs(t.mintDigest(r, keccak256(abi.encodePacked(p))), _two());
        uint256 g = gasleft();
        uint256 id = t.mint(r, p, sigs);
        _record("mint (first)", g - gasleft());

        // second mint: some slots (lockedUntil, balance) already non-zero
        bytes32[] memory p2 = _probes("gas-inv-2");
        AnchoredInvoiceToken.MintRequest memory r2 = _req(p2, 2);
        bytes[] memory sigs2 = _sigs(t.mintDigest(r2, keccak256(abi.encodePacked(p2))), _two());
        g = gasleft();
        uint256 id2 = t.mint(r2, p2, sigs2);
        _record("mint (subsequent)", g - gasleft());

        // rejected duplicate: probe hits the first canonical tag
        bytes32[] memory p3 = _probes("gas-inv-3");
        p3[0] = p[4];
        AnchoredInvoiceToken.MintRequest memory r3 = _req(p3, 3);
        bytes[] memory sigs3 = _sigs(t.mintDigest(r3, keccak256(abi.encodePacked(p3))), _two());
        g = gasleft();
        try t.mint(r3, p3, sigs3) {
            revert("duplicate was accepted");
        } catch {
            _record("mint (rejected duplicate)", g - gasleft());
        }

        // challenge on token 2
        (AnchoredInvoiceToken.Evidence memory e, bytes memory esig) = _evidence(p2[4], uint64(block.timestamp - 1));
        g = gasleft();
        t.challenge(id2, p2, e, esig);
        _record("challenge (void + slash 2 attestors)", g - gasleft());
	for (uint256 i = 0; i < 2; ++i) {
            vm.prank(att[i]);
            t.stake{value: MIN_STAKE}();
        }

        // finalize, transfer, settle on token 1
        vm.warp(block.timestamp + WINDOW + 1);
        g = gasleft();
        t.finalize(id);
        _record("finalize", g - gasleft());

        vm.prank(seller);
        g = gasleft();
        t.transferFrom(seller, investor, id);
        _record("transfer", g - gasleft());

        bytes[] memory ssigs = _sigs(t.settleDigest(id, 100_000e6), _two());
        g = gasleft();
        t.settle(id, 100_000e6, ssigs);
        _record("settle", g - gasleft());
    }
}
