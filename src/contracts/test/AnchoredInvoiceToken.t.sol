// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AnchoredInvoiceToken} from "../src/AnchoredInvoiceToken.sol";
import {InvoiceFixture} from "./InvoiceFixture.sol";

contract AnchoredInvoiceTokenTest is InvoiceFixture {
    // ------------------------------------------------------------ mint
    function test_MintPendingThenFinalizeThenTransfer() public {
        (uint256 id,) = _mintInvoice("inv-1", 1);
        assertEq(t.ownerOf(id), seller);
        assertEq(uint8(t.statusOf(id)), uint8(AnchoredInvoiceToken.Status.Pending));

        vm.prank(seller);
        vm.expectRevert(
            abi.encodeWithSelector(AnchoredInvoiceToken.TransferRestricted.selector, AnchoredInvoiceToken.Status.Pending)
        );
        t.transferFrom(seller, investor, id);

        vm.expectRevert(AnchoredInvoiceToken.ChallengeWindowOpen.selector);
        t.finalize(id);

        vm.warp(block.timestamp + WINDOW + 1);
        t.finalize(id);
        vm.prank(seller);
        t.transferFrom(seller, investor, id);
        assertEq(t.ownerOf(id), investor);
    }

    function test_RevertWhen_ProbeHitsExistingCanonicalTag() public {
        (uint256 id1, bytes32[] memory p1) = _mintInvoice("inv-1", 1);
        // A re-presented invoice whose probe set contains the first canonical tag
        // (e.g. amount moved by <1 %, so it lands in the neighbouring bucket).
        bytes32[] memory p2 = _probes("inv-1-modified");
        p2[0] = p1[4];
        AnchoredInvoiceToken.MintRequest memory r = _req(p2, 2);
        bytes32 d = t.mintDigest(r, keccak256(abi.encodePacked(p2)));
        bytes[] memory sigs = _sigs(d, _two());
        vm.expectRevert(abi.encodeWithSelector(AnchoredInvoiceToken.DuplicateTag.selector, p1[4], id1));
        t.mint(r, p2, sigs);
    }

    function test_RevertWhen_CanonicalNotCenterProbe() public {
        bytes32[] memory p = _probes("x");
        AnchoredInvoiceToken.MintRequest memory r = _req(p, 1);
        r.canonicalTag = p[0];
        vm.expectRevert(AnchoredInvoiceToken.BadProbeSet.selector);
        t.mint(r, p, new bytes[](0));
    }

    function test_RevertWhen_TooFewSignatures() public {
        bytes32[] memory p = _probes("x");
        AnchoredInvoiceToken.MintRequest memory r = _req(p, 1);
        uint256[] memory one = new uint256[](1);
        bytes[] memory sigs = _sigs(t.mintDigest(r, keccak256(abi.encodePacked(p))), one);
        vm.expectRevert(AnchoredInvoiceToken.NotEnoughSignatures.selector);
        t.mint(r, p, sigs);
    }

    function test_RevertWhen_SameAttestorSignsTwice() public {
        bytes32[] memory p = _probes("x");
        AnchoredInvoiceToken.MintRequest memory r = _req(p, 1);
        uint256[] memory dup = new uint256[](2); // [0, 0]
        bytes[] memory sigs = _sigs(t.mintDigest(r, keccak256(abi.encodePacked(p))), dup);
        vm.expectRevert(AnchoredInvoiceToken.SignersNotSorted.selector);
        t.mint(r, p, sigs);
    }

    function test_RevertWhen_SignerIsNotAttestor() public {
        bytes32[] memory p = _probes("x");
        AnchoredInvoiceToken.MintRequest memory r = _req(p, 1);
        bytes32 d = t.mintDigest(r, keccak256(abi.encodePacked(p)));
        t.setAttestor(att[1], false);
        bytes[] memory sigs = _sigs(d, _two());
        vm.expectRevert(abi.encodeWithSelector(AnchoredInvoiceToken.InvalidSigner.selector, att[1]));
        t.mint(r, p, sigs);
    }

    function test_RevertWhen_TamperedRequest() public {
        bytes32[] memory p = _probes("x");
        AnchoredInvoiceToken.MintRequest memory r = _req(p, 1);
        bytes[] memory sigs = _sigs(t.mintDigest(r, keccak256(abi.encodePacked(p))), _two());
        r.faceValue = 999_999e6; // seller inflates the amount after attestation
        vm.expectRevert(); // recovered signers are unrelated addresses
        t.mint(r, p, sigs);
    }

    function test_RevertWhen_Expired() public {
        bytes32[] memory p = _probes("x");
        AnchoredInvoiceToken.MintRequest memory r = _req(p, 1);
        bytes[] memory sigs = _sigs(t.mintDigest(r, keccak256(abi.encodePacked(p))), _two());
        vm.warp(block.timestamp + 2 hours);
        vm.expectRevert(AnchoredInvoiceToken.Expired.selector);
        t.mint(r, p, sigs);
    }

    // ------------------------------------------------------------ challenge
    function test_ChallengeVoidsAndSlashes() public {
        uint64 earlier = uint64(block.timestamp - 5 days);
        (uint256 id, bytes32[] memory p) = _mintInvoice("inv-1", 1);
        (AnchoredInvoiceToken.Evidence memory e, bytes memory sig) = _evidence(p[7], earlier);

        uint256 before = watcher.balance;
        vm.prank(watcher);
        t.challenge(id, p, e, sig);

        assertEq(uint8(t.statusOf(id)), uint8(AnchoredInvoiceToken.Status.Voided));
        assertEq(t.stakeOf(att[0]), MIN_STAKE / 2);
        assertEq(t.stakeOf(att[1]), MIN_STAKE / 2);
        assertEq(t.stakeOf(att[2]), MIN_STAKE); // did not sign
        assertEq(watcher.balance - before, MIN_STAKE); // 2 x 50 %

        // Voided token cannot be finalized or transferred.
        vm.warp(block.timestamp + WINDOW + 1);
        vm.expectRevert(
            abi.encodeWithSelector(AnchoredInvoiceToken.WrongStatus.selector, AnchoredInvoiceToken.Status.Voided)
        );
        t.finalize(id);
    }

    function test_SlashedAttestorsDropBelowMinStake() public {
        (uint256 id, bytes32[] memory p) = _mintInvoice("inv-1", 1);
        (AnchoredInvoiceToken.Evidence memory e, bytes memory sig) = _evidence(p[4], uint64(block.timestamp - 1));
        t.challenge(id, p, e, sig);
        // att[0] and att[1] now hold 5 ETH < MIN_STAKE and can no longer attest.
        bytes32[] memory p2 = _probes("inv-2");
        AnchoredInvoiceToken.MintRequest memory r = _req(p2, 2);
        bytes[] memory sigs = _sigs(t.mintDigest(r, keccak256(abi.encodePacked(p2))), _two());
        vm.expectRevert(abi.encodeWithSelector(AnchoredInvoiceToken.InvalidSigner.selector, att[0]));
        t.mint(r, p2, sigs);
    }

    function test_RevertWhen_ChallengeAfterWindow() public {
        (uint256 id, bytes32[] memory p) = _mintInvoice("inv-1", 1);
        (AnchoredInvoiceToken.Evidence memory e, bytes memory sig) = _evidence(p[4], uint64(block.timestamp - 1));
        vm.warp(block.timestamp + WINDOW + 1);
        vm.expectRevert(AnchoredInvoiceToken.ChallengeWindowClosed.selector);
        t.challenge(id, p, e, sig);
    }

    function test_RevertWhen_EvidenceFromUnregisteredLender() public {
        (uint256 id, bytes32[] memory p) = _mintInvoice("inv-1", 1);
        AnchoredInvoiceToken.Evidence memory e = AnchoredInvoiceToken.Evidence({
            tag: p[4], financedAt: uint64(block.timestamp - 1), lender: vm.addr(0xBAD), ref: bytes32(0)
        });
        bytes memory sig = _sign(0xBAD, t.evidenceDigest(e));
        vm.expectRevert(abi.encodeWithSelector(AnchoredInvoiceToken.NotRegisteredLender.selector, vm.addr(0xBAD)));
        t.challenge(id, p, e, sig);
    }

    function test_RevertWhen_FinancedAfterMint() public {
        (uint256 id, bytes32[] memory p) = _mintInvoice("inv-1", 1);
        (AnchoredInvoiceToken.Evidence memory e, bytes memory sig) = _evidence(p[4], uint64(block.timestamp));
        vm.expectRevert(AnchoredInvoiceToken.FinancedAfterMint.selector);
        t.challenge(id, p, e, sig);
    }

    function test_RevertWhen_TagNotInProbeSet() public {
        (uint256 id, bytes32[] memory p) = _mintInvoice("inv-1", 1);
        (AnchoredInvoiceToken.Evidence memory e, bytes memory sig) =
            _evidence(keccak256("unrelated"), uint64(block.timestamp - 1));
        vm.expectRevert(AnchoredInvoiceToken.TagNotInProbeSet.selector);
        t.challenge(id, p, e, sig);
    }

    // ------------------------------------------------------------ staking & settlement
    function test_StakeLockedDuringChallengeWindow() public {
        _mintInvoice("inv-1", 1);
        vm.prank(att[0]);
        vm.expectRevert();
        t.unstake(1 ether);

        vm.warp(block.timestamp + WINDOW + 1);
        vm.prank(att[0]);
        t.unstake(1 ether);
        assertEq(t.stakeOf(att[0]), MIN_STAKE - 1 ether);
        // the non-signer was never locked
        vm.prank(att[2]);
        t.unstake(1 ether);
    }

    function test_Settle() public {
        (uint256 id,) = _mintInvoice("inv-1", 1);
        vm.warp(block.timestamp + WINDOW + 1);
        t.finalize(id);
        bytes32 d = t.settleDigest(id, 100_000e6);
        t.settle(id, 100_000e6, _sigs(d, _two()));
        assertEq(uint8(t.statusOf(id)), uint8(AnchoredInvoiceToken.Status.Settled));
    }

    // ------------------------------------------------------------ fuzz
    /// Any registered canonical tag blocks every later mint whose probe set contains it.
    function testFuzz_NoTwoTokensShareATag(bytes32 seedA, bytes32 seedB, uint8 slot) public {
        vm.assume(seedA != seedB);
        (uint256 idA, bytes32[] memory pA) = _mintInvoice(seedA, 1);
        bytes32[] memory pB = _probes(seedB);
        pB[slot % 9] = pA[4];
        AnchoredInvoiceToken.MintRequest memory r = _req(pB, 2);
        bytes[] memory sigs = _sigs(t.mintDigest(r, keccak256(abi.encodePacked(pB))), _two());
        vm.expectRevert(abi.encodeWithSelector(AnchoredInvoiceToken.DuplicateTag.selector, pA[4], idA));
        t.mint(r, pB, sigs);
    }
}
