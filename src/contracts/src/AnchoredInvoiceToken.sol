// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC721} from "@openzeppelin/contracts/token/ERC721/ERC721.sol";
import {Ownable} from "@openzeppelin/contracts/access/Ownable.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";

/// @title AnchoredInvoiceToken
/// @notice ERC-721 invoice tokens whose link to the off-chain receivable is
/// vouched for by staked attestors, with duplicate-financing protection.
///
/// Trust model (see paper, Sec. IV):
///  * The off-chain registry computes, through an oblivious PRF, one canonical
///    tag and nine probe tags from the invoice's anchored fields (seller, buyer,
///    amount bucket, due-date bucket). Tags reveal nothing without the PRF key.
///  * m-of-n staked attestors sign that (a) the tags were derived from a
///    buyer-acknowledged invoice and (b) the off-chain registry had no match.
///  * On-chain, a mint reverts if any probe tag equals a canonical tag already
///    registered here (duplicate tokenisation is impossible without the
///    attestors lying about the tags).
///  * Off-chain financings are invisible to the chain, so every mint starts
///    `Pending` for a challenge window. A registered lender's signed receipt
///    showing it financed one of the probe tags *before* the mint voids the
///    token and slashes the attestors who signed it; the slash pays the
///    challenger. Attestor stake is locked until their last signature's
///    challenge window has passed.
///
/// Reused code: OpenZeppelin Contracts v5.1.0 (MIT) for ERC-721, ownership,
/// re-entrancy guard, EIP-712 hashing and ECDSA recovery. Everything else in
/// this file is ours.
contract AnchoredInvoiceToken is ERC721, EIP712, Ownable, ReentrancyGuard {
    // ------------------------------------------------------------------ types
    enum Status {
        None,
        Pending,
        Active,
        Voided,
        Settled
    }

    struct MintRequest {
        address seller;        // receives the token
        uint128 faceValue;     // amount payable by the buyer (token units)
        uint64 dueDate;        // unix time
        bytes32 canonicalTag;  // must equal probeTags[CENTER]
        bytes32 buyerAckHash;  // hash of the buyer's acknowledgement (kept off-chain)
        uint64 deadline;       // signatures expire
        uint256 nonce;
    }

    struct InvoiceRecord {
        address seller;
        uint128 faceValue;
        uint64 dueDate;
        uint64 mintedAt;
        Status status;
        bytes32 canonicalTag;
        bytes32 probeRoot;     // keccak256(abi.encodePacked(probeTags))
        address[] signers;     // attestors accountable for this mint
    }

    struct Evidence {
        bytes32 tag;           // tag the lender registered off-chain
        uint64 financedAt;     // when the lender financed it
        address lender;        // must be the signer
        bytes32 ref;           // lender's internal reference (opaque)
    }

    // -------------------------------------------------------------- constants
    uint256 public constant N_PROBES = 9;
    uint256 public constant CENTER = 4;
    uint256 public constant BPS = 10_000;

    bytes32 public constant MINT_TYPEHASH = keccak256(
        "Mint(address seller,uint128 faceValue,uint64 dueDate,bytes32 canonicalTag,bytes32 probeRoot,"
        "bytes32 buyerAckHash,uint64 deadline,uint256 nonce)"
    );
    bytes32 public constant SETTLE_TYPEHASH = keccak256("Settle(uint256 tokenId,uint128 paidAmount)");
    bytes32 public constant EVIDENCE_TYPEHASH =
        keccak256("Evidence(bytes32 tag,uint64 financedAt,address lender,bytes32 ref)");

    // ----------------------------------------------------------------- config
    uint256 public immutable threshold;         // m in m-of-n
    uint256 public immutable minStake;
    uint64 public immutable challengeWindow;    // seconds
    uint256 public immutable slashBps;          // share of each signer's stake slashed

    // ------------------------------------------------------------------ state
    mapping(address => bool) public isAttestor;
    mapping(address => uint256) public stakeOf;
    mapping(address => uint64) public lockedUntil;
    mapping(address => bool) public isLender;

    mapping(bytes32 => uint256) public tokenOfTag; // canonical tag => tokenId (0 = none)
    mapping(bytes32 => bool) public usedDigest;
    mapping(uint256 => InvoiceRecord) internal _invoices;
    uint256 public nextId = 1;

    // ----------------------------------------------------------------- events
    event AttestorSet(address indexed attestor, bool enabled);
    event LenderSet(address indexed lender, bool enabled);
    event Staked(address indexed attestor, uint256 amount);
    event Unstaked(address indexed attestor, uint256 amount);
    event Minted(
        uint256 indexed tokenId, address indexed seller, bytes32 canonicalTag, bytes32[] probeTags, uint128 faceValue
    );
    event Finalized(uint256 indexed tokenId);
    event Challenged(uint256 indexed tokenId, address indexed challenger, address indexed lender, bytes32 tag);
    event Slashed(address indexed attestor, uint256 amount);
    event Settled(uint256 indexed tokenId, uint128 paidAmount);

    // ----------------------------------------------------------------- errors
    error Expired();
    error BadProbeSet();
    error DuplicateTag(bytes32 tag, uint256 existingTokenId);
    error ReplayedRequest();
    error NotEnoughSignatures();
    error SignersNotSorted();
    error InvalidSigner(address signer);
    error WrongStatus(Status status);
    error ChallengeWindowOpen();
    error ChallengeWindowClosed();
    error TagNotInProbeSet();
    error NotRegisteredLender(address signer);
    error FinancedAfterMint();
    error StakeLocked(uint64 until);
    error InsufficientStake();
    error TransferRestricted(Status status);
    error PayoutFailed();

    constructor(uint256 threshold_, uint256 minStake_, uint64 challengeWindow_, uint256 slashBps_)
        ERC721("Anchored Invoice", "AINV")
        EIP712("AnchoredInvoiceToken", "1")
        Ownable(msg.sender)
    {
        require(threshold_ > 0 && slashBps_ <= BPS, "bad config");
        threshold = threshold_;
        minStake = minStake_;
        challengeWindow = challengeWindow_;
        slashBps = slashBps_;
    }

    // ------------------------------------------------------------ governance
    function setAttestor(address a, bool enabled) external onlyOwner {
        isAttestor[a] = enabled;
        emit AttestorSet(a, enabled);
    }

    function setLender(address l, bool enabled) external onlyOwner {
        isLender[l] = enabled;
        emit LenderSet(l, enabled);
    }

    // ---------------------------------------------------------------- staking
    function stake() external payable {
        stakeOf[msg.sender] += msg.value;
        emit Staked(msg.sender, msg.value);
    }

    function unstake(uint256 amount) external nonReentrant {
        if (block.timestamp <= lockedUntil[msg.sender]) revert StakeLocked(lockedUntil[msg.sender]);
        if (amount > stakeOf[msg.sender]) revert InsufficientStake();
        stakeOf[msg.sender] -= amount;
        (bool ok,) = msg.sender.call{value: amount}("");
        if (!ok) revert PayoutFailed();
        emit Unstaked(msg.sender, amount);
    }

    // ------------------------------------------------------------------ mint
    function mintDigest(MintRequest calldata r, bytes32 probeRoot) public view returns (bytes32) {
        return _hashTypedDataV4(
            keccak256(
                abi.encode(
                    MINT_TYPEHASH,
                    r.seller,
                    r.faceValue,
                    r.dueDate,
                    r.canonicalTag,
                    probeRoot,
                    r.buyerAckHash,
                    r.deadline,
                    r.nonce
                )
            )
        );
    }

    function mint(MintRequest calldata r, bytes32[] calldata probeTags, bytes[] calldata sigs)
        external
        returns (uint256 tokenId)
    {
        if (block.timestamp > r.deadline) revert Expired();
        if (probeTags.length != N_PROBES || probeTags[CENTER] != r.canonicalTag) revert BadProbeSet();

        // On-chain duplicate check: no probe may hit an existing canonical tag.
        for (uint256 i = 0; i < N_PROBES; ++i) {
            uint256 existing = tokenOfTag[probeTags[i]];
            if (existing != 0) revert DuplicateTag(probeTags[i], existing);
        }

        bytes32 probeRoot = keccak256(abi.encodePacked(probeTags));
        bytes32 digest = mintDigest(r, probeRoot);
        if (usedDigest[digest]) revert ReplayedRequest();
        usedDigest[digest] = true;

        address[] memory signers = _verifyAttestors(digest, sigs);

        tokenId = nextId++;
        InvoiceRecord storage inv = _invoices[tokenId];
        inv.seller = r.seller;
        inv.faceValue = r.faceValue;
        inv.dueDate = r.dueDate;
        inv.mintedAt = uint64(block.timestamp);
        inv.status = Status.Pending;
        inv.canonicalTag = r.canonicalTag;
        inv.probeRoot = probeRoot;
        inv.signers = signers;
        tokenOfTag[r.canonicalTag] = tokenId;

        uint64 unlock = uint64(block.timestamp) + challengeWindow;
        for (uint256 i = 0; i < signers.length; ++i) {
            if (lockedUntil[signers[i]] < unlock) lockedUntil[signers[i]] = unlock;
        }

        _mint(r.seller, tokenId);
        emit Minted(tokenId, r.seller, r.canonicalTag, probeTags, r.faceValue);
    }

    // -------------------------------------------------------- challenge flow
    function evidenceDigest(Evidence calldata e) public view returns (bytes32) {
        return _hashTypedDataV4(keccak256(abi.encode(EVIDENCE_TYPEHASH, e.tag, e.financedAt, e.lender, e.ref)));
    }

    function settleDigest(uint256 tokenId, uint128 paidAmount) public view returns (bytes32) {
        return _hashTypedDataV4(keccak256(abi.encode(SETTLE_TYPEHASH, tokenId, paidAmount)));
    }

    /// @notice Void a pending token by proving an earlier off-chain financing
    /// of one of its probe tags. Anyone can submit; the slash goes to the caller.
    function challenge(uint256 tokenId, bytes32[] calldata probeTags, Evidence calldata e, bytes calldata lenderSig)
        external
        nonReentrant
    {
        InvoiceRecord storage inv = _invoices[tokenId];
        if (inv.status != Status.Pending) revert WrongStatus(inv.status);
        if (block.timestamp > inv.mintedAt + challengeWindow) revert ChallengeWindowClosed();
        if (probeTags.length != N_PROBES || keccak256(abi.encodePacked(probeTags)) != inv.probeRoot) {
            revert BadProbeSet();
        }
        bool found;
        for (uint256 i = 0; i < N_PROBES; ++i) {
            if (probeTags[i] == e.tag) {
                found = true;
                break;
            }
        }
        if (!found) revert TagNotInProbeSet();

        address signer = ECDSA.recover(evidenceDigest(e), lenderSig);
        if (signer != e.lender || !isLender[signer]) revert NotRegisteredLender(signer);
        if (e.financedAt >= inv.mintedAt) revert FinancedAfterMint();

        inv.status = Status.Voided;
        uint256 reward;
        for (uint256 i = 0; i < inv.signers.length; ++i) {
            address a = inv.signers[i];
            uint256 cut = (stakeOf[a] * slashBps) / BPS;
            stakeOf[a] -= cut;
            reward += cut;
            emit Slashed(a, cut);
        }
        emit Challenged(tokenId, msg.sender, signer, e.tag);
        (bool ok,) = msg.sender.call{value: reward}("");
        if (!ok) revert PayoutFailed();
    }

    function finalize(uint256 tokenId) external {
        InvoiceRecord storage inv = _invoices[tokenId];
        if (inv.status != Status.Pending) revert WrongStatus(inv.status);
        if (block.timestamp <= inv.mintedAt + challengeWindow) revert ChallengeWindowOpen();
        inv.status = Status.Active;
        emit Finalized(tokenId);
    }

    /// @notice m-of-n attestors confirm the buyer paid. Payment distribution to
    /// the holder is out of scope for this prototype.
    function settle(uint256 tokenId, uint128 paidAmount, bytes[] calldata sigs) external {
        InvoiceRecord storage inv = _invoices[tokenId];
        if (inv.status != Status.Active) revert WrongStatus(inv.status);
        _verifyAttestors(settleDigest(tokenId, paidAmount), sigs);
        inv.status = Status.Settled;
        emit Settled(tokenId, paidAmount);
    }

    // ------------------------------------------------------------------ views
    function invoiceOf(uint256 tokenId) external view returns (InvoiceRecord memory) {
        return _invoices[tokenId];
    }

    function statusOf(uint256 tokenId) external view returns (Status) {
        return _invoices[tokenId].status;
    }

    // --------------------------------------------------------------- internals
    /// @dev OpenZeppelin v5 routes mint, transfer and burn through `_update`.
    /// Mints are always allowed; transfers only once the token is Active.
    function _update(address to, uint256 tokenId, address auth) internal override returns (address) {
        if (_ownerOf(tokenId) != address(0)) {
            Status s = _invoices[tokenId].status;
            if (s != Status.Active) revert TransferRestricted(s);
        }
        return super._update(to, tokenId, auth);
    }

    /// @dev Signatures must come from distinct, enabled, sufficiently staked
    /// attestors, supplied in strictly increasing signer-address order.
    function _verifyAttestors(bytes32 digest, bytes[] calldata sigs) internal view returns (address[] memory signers) {
        if (sigs.length < threshold) revert NotEnoughSignatures();
        signers = new address[](sigs.length);
        address last;
        for (uint256 i = 0; i < sigs.length; ++i) {
            address s = ECDSA.recover(digest, sigs[i]);
            if (s <= last) revert SignersNotSorted();
            if (!isAttestor[s] || stakeOf[s] < minStake) revert InvalidSigner(s);
            signers[i] = s;
            last = s;
        }
    }
}
