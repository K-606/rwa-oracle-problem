// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console} from "forge-std/Script.sol";
import {AnchoredInvoiceToken} from "../src/AnchoredInvoiceToken.sol";

/// Optional testnet deployment (not needed to reproduce the paper).
///
///   export SEPOLIA_RPC_URL=...  PRIVATE_KEY=0x...
///   forge script script/Deploy.s.sol --rpc-url sepolia --broadcast
contract Deploy is Script {
    function run() external returns (AnchoredInvoiceToken t) {
        uint256 pk = vm.envUint("PRIVATE_KEY");
        vm.startBroadcast(pk);
        // 2-of-n attestors, 0.01 ETH minimum stake, 3-day window, 50 % slash
        t = new AnchoredInvoiceToken(2, 0.01 ether, 3 days, 5_000);
        vm.stopBroadcast();
        console.log("AnchoredInvoiceToken deployed at", address(t));
    }
}
