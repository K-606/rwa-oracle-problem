// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {AnchoredInvoiceToken} from "../src/AnchoredInvoiceToken.sol";

/// Shared fixture: 3 staked attestors (2-of-3), one registered lender, helpers
/// to build probe sets, sign EIP-712 digests and mint.
abstract contract InvoiceFixture is Test {
    AnchoredInvoiceToken t;

    uint256 constant THRESHOLD = 2;
    uint256 constant MIN_STAKE = 10 ether;
    uint64 constant WINDOW = 3 days;
    uint256 constant SLASH_BPS = 5_000; // 50 %

    // Attestor keys, sorted by address in setUp.
    uint256[3] attPk;
    address[3] att;
    uint256 lenderPk = 0xB0B;
    address lender;
    address seller;
    address investor;
    address watcher;

    receive() external payable {} // the test contract itself collects slashes in one test

    function setUp() public {
        seller = makeAddr("seller");
        investor = makeAddr("investor");
        watcher = makeAddr("watcher");
        t = new AnchoredInvoiceToken(THRESHOLD, MIN_STAKE, WINDOW, SLASH_BPS);
        uint256[3] memory pks = [uint256(0xA11CE), uint256(0xA22CE), uint256(0xA33CE)];
        // insertion sort by address so signatures can be passed in ascending order
        for (uint256 i = 0; i < 3; ++i) {
            for (uint256 j = i + 1; j < 3; ++j) {
                if (vm.addr(pks[j]) < vm.addr(pks[i])) (pks[i], pks[j]) = (pks[j], pks[i]);
            }
        }
        for (uint256 i = 0; i < 3; ++i) {
            attPk[i] = pks[i];
            att[i] = vm.addr(pks[i]);
            t.setAttestor(att[i], true);
            vm.deal(att[i], 100 ether);
            vm.prank(att[i]);
            t.stake{value: MIN_STAKE}();
        }
        lender = vm.addr(lenderPk);
        t.setLender(lender, true);
        vm.warp(1_750_000_000);
    }

    // ------------------------------------------------------------ helpers
    function _probes(bytes32 seed) internal pure returns (bytes32[] memory p) {
        p = new bytes32[](9);
        for (uint256 i = 0; i < 9; ++i) p[i] = keccak256(abi.encode(seed, i));
    }

    function _req(bytes32[] memory probes, uint256 nonce) internal view returns (AnchoredInvoiceToken.MintRequest memory r) {
        r = AnchoredInvoiceToken.MintRequest({
            seller: seller,
            faceValue: 100_000e6,
            dueDate: uint64(block.timestamp + 45 days),
            canonicalTag: probes[4],
            buyerAckHash: keccak256("buyer-ack"),
            deadline: uint64(block.timestamp + 1 hours),
            nonce: nonce
        });
    }

    function _sign(uint256 pk, bytes32 digest) internal pure returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pk, digest);
        return abi.encodePacked(r, s, v);
    }

    function _sigs(bytes32 digest, uint256[] memory idx) internal view returns (bytes[] memory s) {
        s = new bytes[](idx.length);
        for (uint256 i = 0; i < idx.length; ++i) s[i] = _sign(attPk[idx[i]], digest);
    }

    function _two() internal pure returns (uint256[] memory idx) {
        idx = new uint256[](2);
        idx[0] = 0;
        idx[1] = 1;
    }

    function _mintInvoice(bytes32 seed, uint256 nonce) internal returns (uint256 id, bytes32[] memory probes) {
        probes = _probes(seed);
        AnchoredInvoiceToken.MintRequest memory r = _req(probes, nonce);
        bytes32 d = t.mintDigest(r, keccak256(abi.encodePacked(probes)));
        id = t.mint(r, probes, _sigs(d, _two()));
    }

    function _evidence(bytes32 tag, uint64 financedAt)
        internal
        view
        returns (AnchoredInvoiceToken.Evidence memory e, bytes memory sig)
    {
        e = AnchoredInvoiceToken.Evidence({tag: tag, financedAt: financedAt, lender: lender, ref: bytes32("LN-42")});
        sig = _sign(lenderPk, t.evidenceDigest(e));
    }
}
