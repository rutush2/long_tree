from datetime import datetime
import pandas as pd
import requests
import streamlit as st


API_BASE = "http://127.0.0.1:8000"

st.set_page_config(page_title="LongTree Storage Inspector", layout="wide")
st.title("LongTree Storage Inspector")

if "history" not in st.session_state:
    st.session_state.history = []


def fetch_status() -> dict | None:
    try:
        response = requests.get(f"{API_BASE}/admin/status", timeout=3)
        if response.status_code == 200:
            return response.json()
    except requests.RequestException:
        return None
    return None


def fetch_records(prefix: str = "") -> list[dict]:
    try:
        response = requests.get(f"{API_BASE}/kv/scan", params={"prefix": prefix}, timeout=3)
        if response.status_code == 200:
            return response.json()
    except requests.RequestException:
        pass
    try:
        fallback = requests.get(f"{API_BASE}/admin/records", timeout=3)
        if fallback.status_code == 200:
            items = fallback.json()
            return [r for r in items if not prefix or r["key"].startswith(prefix)]
    except requests.RequestException:
        pass
    return []


with st.sidebar:
    st.subheader("Storage Actions")
    if st.button("Sync Now", key="btn_refresh", use_container_width=True):
        st.rerun()

    if st.button("Load 40 Sample Records", key="btn_seed", use_container_width=True):
        batch = [
            {
                "key": f"session:usr_{1000 + i}",
                "value": f"role=member;region=eu-central;tier={i % 3}",
            }
            for i in range(40)
        ]
        try:
            res = requests.post(f"{API_BASE}/kv/batch", json={"items": batch}, timeout=5)
            if res.status_code == 200:
                st.success("Inserted 40 records")
                st.rerun()
            else:
                st.error(f"Error {res.status_code}: {res.text}")
        except requests.RequestException as exc:
            st.error(f"Request failed: {exc}")

    if st.button("Flush MemTable to Disk", key="btn_flush", use_container_width=True):
        try:
            res = requests.post(f"{API_BASE}/admin/flush", timeout=5)
            if res.status_code == 200:
                data = res.json()
                if data.get("flushed"):
                    st.success(f"Flushed {data['entry_count']} keys to {data['file']}")
                else:
                    st.info("MemTable is empty")
                st.rerun()
            else:
                st.error(f"Flush error {res.status_code}: {res.text}")
        except requests.RequestException as exc:
            st.error(f"Request failed: {exc}")

    if st.button("Compact SSTables", key="btn_compact", use_container_width=True):
        try:
            res = requests.post(f"{API_BASE}/admin/compact", timeout=5)
            if res.status_code == 200:
                data = res.json()
                if data.get("compacted"):
                    st.success(f"Compacted into {data['output_file']} ({data['entry_count']} live keys)")
                else:
                    st.info(data.get("reason", "Compaction skipped"))
                st.rerun()
            else:
                detail = res.json().get("detail", res.text) if res.headers.get("content-type") == "application/json" else res.text
                st.error(f"Compaction error {res.status_code}: {detail}")
        except requests.RequestException as exc:
            st.error(f"Request failed: {exc}")


initial_status = fetch_status()
if initial_status is None:
    st.error("FastAPI server is offline. Start it with: uvicorn api.main:app")
    st.stop()

initial_records = fetch_records("")
sorted_recent_records = sorted(initial_records, key=lambda r: r.get("timestamp", 0), reverse=True)
existing_keys = [r["key"] for r in sorted_recent_records]

op_col1, op_col2 = st.columns(2)

with op_col1:
    st.subheader("Write Key")
    with st.form("put_form"):
        put_key = st.text_input("Key", value="session:usr_8412", key="input_put_key")
        put_val = st.text_input("Value", value="role=admin;region=eu-central", key="input_put_val")
        if st.form_submit_button("Save Record", use_container_width=True):
            res = requests.post(f"{API_BASE}/kv", json={"key": put_key, "value": put_val}, timeout=3)
            if res.status_code == 200:
                payload = res.json()
                msg = f"Saved '{payload['key']}'"
                if payload["flushed"]:
                    msg += " (triggered SSTable flush)"
                st.success(msg)
                st.rerun()
            else:
                st.error(res.text)

with op_col2:
    st.subheader("Delete Key")
    with st.form("delete_form"):
        if existing_keys:
            selected_del = st.selectbox("Select Key", options=existing_keys, key="select_del_key")
        else:
            selected_del = ""
            st.info("No keys stored yet.")
        if st.form_submit_button("Delete Record", use_container_width=True, disabled=not bool(existing_keys)):
            res = requests.delete(f"{API_BASE}/kv/{selected_del}", timeout=3)
            if res.status_code == 200:
                st.success(f"Deleted '{selected_del}'")
                st.rerun()
            else:
                st.error(res.text)

st.divider()

prefix_filter = st.text_input(
    "Prefix Scan Filter (leave empty to show all records, or type a prefix such as session:)",
    value="",
    key="input_prefix_filter",
)


@st.fragment(run_every="2s")
def render_live_monitor(active_prefix: str) -> None:
    status = fetch_status()
    if status is None:
        st.warning("Waiting for FastAPI connection...")
        return

    matched_records = fetch_records(active_prefix.strip())
    stats = status["stats"]
    total_sst_bytes = sum(item["size_bytes"] for item in status["sstables"])
    threshold = status.get("auto_compact_threshold", 3)

    now_label = datetime.now().astimezone().strftime("%H:%M:%S")
    st.caption(f"Auto-sync active (every 2s) | Last update: {now_label} | Auto-compaction threshold: {threshold} SSTables")

    snapshot = {
        "Time": now_label,
        "MemTable (Bytes)": status["memtable_bytes"],
        "WAL (Bytes)": status["wal_bytes"],
        "SSTables (Bytes)": total_sst_bytes,
    }
    if not st.session_state.history or (
        st.session_state.history[-1]["MemTable (Bytes)"] != snapshot["MemTable (Bytes)"]
        or st.session_state.history[-1]["WAL (Bytes)"] != snapshot["WAL (Bytes)"]
        or st.session_state.history[-1]["SSTables (Bytes)"] != snapshot["SSTables (Bytes)"]
    ):
        st.session_state.history.append(snapshot)
        if len(st.session_state.history) > 25:
            st.session_state.history.pop(0)

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("MemTable Bytes", f"{status['memtable_bytes']} / {status['memtable_max_bytes']}")
    col2.metric("Active WAL Bytes", status["wal_bytes"])
    col3.metric("SSTable Files", f"{status['sstable_count']} / {threshold}")
    col4.metric("Flushes / Compactions", f"{stats['flushes']} / {stats['compactions']}")
    col5.metric("Bloom Filter Skips", f"{stats['bloom_skips']} / {stats['bloom_checks']}")

    fill_ratio = min(1.0, status["memtable_bytes"] / max(1, status["memtable_max_bytes"]))
    st.progress(fill_ratio, text=f"MemTable Buffer Fill: {int(fill_ratio * 100)}%")

    last_comp = status.get("last_compaction")
    if last_comp:
        st.info(
            f"Last Compaction at {last_comp['timestamp']}: merged {last_comp['merged_files']} SSTables into {last_comp['output_file']} ({last_comp['live_entries']} live keys)"
        )

    st.divider()

    header_label = (
        f"Prefix Scan Results for '{active_prefix.strip()}' ({len(matched_records)} matches)"
        if active_prefix.strip()
        else f"All Active Records ({len(matched_records)} total across RAM & Disk)"
    )
    st.subheader(header_label)
    if matched_records:
        ordered = sorted(matched_records, key=lambda r: r.get("timestamp", 0), reverse=True)
        clean_all = [
            {
                "Key": item["key"],
                "Value": item["value"],
                "Storage Location": item["location"],
                "Updated": datetime.fromtimestamp(item["timestamp"]).astimezone().strftime("%H:%M:%S")
                if item.get("timestamp")
                else "-",
            }
            for item in ordered
        ]
        st.dataframe(clean_all, use_container_width=True, hide_index=True)
    else:
        st.info("No matching active records found.")

    st.divider()

    st.subheader("Live Storage Footprint Over Time")
    hist_df = pd.DataFrame(st.session_state.history).set_index("Time")
    st.bar_chart(
        hist_df,
        color=["#2563EB", "#F59E0B", "#10B981"],
        height=260,
        stack=False,
    )

    st.subheader("SSTable File Sizes (Bytes)")
    if status["sstables"]:
        sst_df = pd.DataFrame(status["sstables"]).set_index("file")
        st.bar_chart(sst_df["size_bytes"], color="#3B82F6", height=240)
    else:
        st.info("Flush the MemTable or load sample records to see SSTable file sizes.")

    st.divider()

    st.subheader(f"MemTable Staging Buffer ({status['memtable_entries']} unflushed keys in RAM)")
    if status["memtable_preview"]:
        clean_mem = [
            {
                "Key": item["key"],
                "Status": "TOMBSTONE" if item["is_delete"] else "ACTIVE",
                "Value": "-" if item["is_delete"] else item["value"],
                "Updated": datetime.fromtimestamp(item["timestamp"]).astimezone().strftime("%H:%M:%S"),
            }
            for item in status["memtable_preview"]
        ]
        st.dataframe(clean_mem, use_container_width=True, hide_index=True)
    else:
        st.info("MemTable is currently empty.")

    st.subheader(f"On-Disk SSTables ({status['sstable_count']} files)")
    if status["sstables"]:
        clean_sst = [
            {
                "File Name": item["file"],
                "Size (Bytes)": item["size_bytes"],
            }
            for item in status["sstables"]
        ]
        st.dataframe(clean_sst, use_container_width=True, hide_index=True)
    else:
        st.info("No SSTables flushed to disk yet.")


render_live_monitor(prefix_filter)
