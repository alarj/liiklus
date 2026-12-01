from __future__ import annotations

import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_cross_class_filter_controls_and_result_metadata_are_present() -> None:
    html = (PROJECT_ROOT / "ui/index.html").read_text(encoding="utf-8")

    assert 'id="crossClassDedupInput"' in html
    assert 'id="crossClassThresholdGroup"' in html
    assert 'id="crossClassIouInput"' in html
    assert 'id="resultCrossClassDedup"' in html
    assert 'id="resultCrossClassIouRow"' in html
    assert 'id="profileSelect"' in html
    assert 'id="resultProfile"' in html
    assert 'id="detectionAreaInput"' in html
    assert 'id="detectionAreaRow"' in html
    assert 'id="detectionAreaOverlay"' in html
    assert 'id="liveTab"' in html
    assert 'id="liveProfileSelect"' in html
    assert 'id="liveAnnotatedImage"' in html
    assert 'id="liveDetectionAreaOverlay"' in html
    assert 'id="liveHistoryButton"' in html
    assert 'id="liveHistoryDialog"' in html
    assert 'id="liveHistoryCandidateButton"' in html


def test_cross_class_filter_is_sent_to_analysis_and_training_requests() -> None:
    javascript = (PROJECT_ROOT / "ui/assets/app-v2.js").read_text(encoding="utf-8")

    assert "...crossClassRequestOptions()" in javascript
    assert "Object.entries(crossClassRequestOptions())" in javascript
    assert 'cross_class_dedup: "0"' in javascript
    assert 'cross_class_dedup: "1"' in javascript
    assert 'options.cross_class_iou_threshold = threshold' in javascript
    assert "profile: elements.profileSelect.value" in javascript
    assert 'body.append("profile", elements.profileSelect.value)' in javascript
    assert 'live-frame?' in javascript
    assert 'configureDetectionAreaOverlay(elements.liveDetectionAreaOverlay' in javascript
    assert 'viewer_id: state.live.viewerId' in javascript
    assert 'state.live.viewerId = crypto.randomUUID()' in javascript
    assert 'poll_interval_seconds: elements.liveIntervalInput.value' in javascript
    assert '"/training-pool/live-frame"' in javascript
    assert '!state.live.paused || !state.live.history.length' in javascript


def test_cross_class_filter_ui_texts_are_translated() -> None:
    translations = json.loads(
        (PROJECT_ROOT / "ui/assets/i18n/et.json").read_text(encoding="utf-8")
    )

    assert translations["upload.cross_class_dedup"]
    assert translations["upload.cross_class_iou_label"]
    assert translations["results.cross_class_dedup"]
    assert translations["results.cross_class_iou"]
    assert translations["upload.profile_label"]
    assert translations["upload.show_detection_area"]
    assert translations["results.profile"]
    assert translations["classes.van-truck"]
    assert translations["nav.live"]
    assert translations["live.start"]
    assert translations["live.history.open"]
    assert translations["live.history.sent"]


def test_live_monitoring_requires_a_positive_integer_interval() -> None:
    javascript = (PROJECT_ROOT / "ui/assets/app-v2.js").read_text(encoding="utf-8")

    assert 'profile?.capture_interval_seconds == null ? ""' in javascript
    assert 'preventInvalidLiveIntervalKey' in javascript
    assert '["-", "+", ".", ",", "e", "E"]' in javascript
    assert '/^[1-9]\\d*$/.test(value)' in javascript
    assert 'input.value = input.dataset.lastValid || ""' in javascript
    assert 'Number.isInteger(value)' in javascript
    assert '!validLiveInterval()' in javascript


def test_user_role_opens_live_view_and_hides_training_controls() -> None:
    javascript = (PROJECT_ROOT / "ui/assets/app-v2.js").read_text(encoding="utf-8")

    assert 'state.user?.role === "ADMIN"' in javascript
    assert 'switchView(isAdmin() ? "analysis" : "live")' in javascript
    assert 'elements.trainingTab.classList.toggle("hidden", !admin)' in javascript
    assert 'elements.candidateButton.classList.toggle("hidden", !admin)' in javascript
    assert 'elements.liveHistoryCandidateButton.classList.toggle("hidden", !admin)' in javascript
    assert 'elements.liveHistoryButton.classList.toggle("hidden", !state.live.paused' in javascript


def test_live_history_modal_contract() -> None:
    html = (PROJECT_ROOT / "ui/index.html").read_text(encoding="utf-8")
    javascript = (PROJECT_ROOT / "ui/assets/app-v2.js").read_text(encoding="utf-8")

    assert 'id="liveHistoryPreviousButton"' in html
    assert 'id="liveHistoryNextButton"' in html
    assert 'id="liveHistoryPosition"' in html
    assert 'id="liveHistoryAnnotatedImage"' in html
    assert 'id="liveHistoryDownloadButton"' in html
    assert 'id="liveHistorySavedStatus"' in html
    assert 'id="liveAverageApiResponse"' in html
    assert "state.live.history = state.live.history.slice(-liveHistoryLimit())" in javascript
    assert "state.live.pauseAnchorHash = imageHash" in javascript
    assert "state.live.pauseAnchorHash !== imageHash" in javascript
    assert "elements.liveHistoryDialog.inert = true" in javascript
    assert "elements.liveHistoryDialog.inert = false" in javascript
    assert 'entry.trainingStatus = "sent"' in javascript
    assert 'entry.trainingStatus = "already"' in javascript
    assert "downloadLiveHistoryImage" in javascript
    assert "downloadRenderedResult(result, profile, elements.liveDetectionAreaInput.checked, filename)" in javascript
    assert 'safeFilenamePrefix(profile?.name || profile?.code || "live", 15)' in javascript
    assert "localFilenameTimestamp(result.request_received_at)" in javascript
    assert "recordLiveProcessingDuration(result)" in javascript
    assert "Math.round(state.live.processingDurationTotalMs / state.live.processingDurationCount)" in javascript


def test_live_view_headings_and_camera_source_contract() -> None:
    html = (PROJECT_ROOT / "ui/index.html").read_text(encoding="utf-8")
    javascript = (PROJECT_ROOT / "ui/assets/app-v2.js").read_text(encoding="utf-8")
    translations = json.loads(
        (PROJECT_ROOT / "ui/assets/i18n/et.json").read_text(encoding="utf-8")
    )

    assert translations["app.title"] == "Sõidukite tuvastamine"
    assert translations["app.lead"].startswith("Masinõppel põhinev rakendus")
    assert translations["live.source_intro"].startswith("Reaalajas seire, aluseks")
    assert translations["live.result_title_with_profile"] == "{profile}, viimane kaader"
    assert translations["live.history.title_with_profile"] == "{profile}, viimased kaadrid"
    assert 'href="https://ristmikud.tallinn.ee/"' in html
    assert 'id="live-result-title" class="live-section-description"' in html
    assert 'id="live-history-title" class="live-section-description"' in html
    assert 'translate("live.result_title_with_profile", { profile: profileName })' in javascript
    assert 'translate("live.history.title_with_profile", { profile: profileName })' in javascript


def test_training_candidate_actions_and_dialogs_are_present() -> None:
    html = (PROJECT_ROOT / "ui/index.html").read_text(encoding="utf-8")
    javascript = (PROJECT_ROOT / "ui/assets/app-v2.js").read_text(encoding="utf-8")
    translations = json.loads(
        (PROJECT_ROOT / "ui/assets/i18n/et.json").read_text(encoding="utf-8")
    )

    assert 'id="editCandidateDialog"' in html
    assert 'id="candidateDownloadDialog"' in html
    assert 'id="downloadAnnotatedButton"' in html
    assert 'id="packageContentsDialog"' in html
    assert 'id="packageContentsList"' in html
    assert 'id="removeAllPackageImagesButton"' in html
    assert 'id="confirmationDialog"' in html
    assert 'id="candidateMessage"' in html
    assert 'method: "PATCH"' in javascript
    assert 'handleProfileChange();\n    selectFile(file);' in javascript
    assert "candidate.download_filename" in javascript
    assert "_margend" in javascript
    assert "elements.detectionAreaInput.checked" in javascript
    assert "image.filename" in javascript
    assert 'elements.packageSelect.addEventListener("change", updateAddButton)' in javascript
    assert "removeAllFromPackage" in javascript
    assert "candidate-package-remove" in javascript
    assert "window.confirm" not in javascript
    assert "requestConfirmation" in javascript
    assert "downloadCandidateImage(candidate, false)" in javascript
    assert 'masked=${masked ? "true" : "false"}' in javascript
    assert translations["training.delete"] == "Kustuta"
    assert translations["training.analyze"] == "Analüüsi"
    assert translations["training.download_masked"] == "Maskiga originaalpilt"
    assert translations["training.remove_all"] == "Eemalda kõik"


def test_auto_source_schema_and_insert_contract() -> None:
    schema = (PROJECT_ROOT / "db/schema/001_core_schema.sql").read_text(
        encoding="utf-8"
    )
    database = (PROJECT_ROOT / "database.py").read_text(encoding="utf-8")

    assert "auto_source NUMBER(1)" in schema
    assert "original_filename, auto_source" in database
    assert ":original_filename, :auto_source" in database
