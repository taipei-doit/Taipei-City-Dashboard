<!-- Developed by Taipei Urban Intelligence Center 2023-2024-->

<script setup>
import { ref, defineProps, watch, computed, onBeforeUnmount } from "vue";
import { storeToRefs } from "pinia";
import DashboardComponent from "../../../dashboardComponent/DashboardComponent.vue";
import { useDialogStore } from "../../../store/dialogStore";
import { useAdminStore } from "../../../store/adminStore";
import { useContentStore } from "../../../store/contentStore";
import { useAuthStore } from "../../../store/authStore.js";

import DialogContainer from "../DialogContainer.vue";
import InputTags from "../../utilities/forms/InputTags.vue";
import SelectButtons from "../../utilities/forms/SelectButtons.vue";
import HistoryChart from "../../charts/HistoryChart.vue";

import { chartsPerDataType } from "../../../assets/configs/apexcharts/chartTypes";
import { timeTerms } from "../../../assets/configs/AllTimes";
import { mapTypes } from "../../../assets/configs/mapbox/mapConfig";
import http from "../../../router/axios";

const dialogStore = useDialogStore();
const adminStore = useAdminStore();
const contentStore = useContentStore();
const authStore = useAuthStore();

const props = defineProps(["searchParams"]);

const { currentComponent } = storeToRefs(adminStore);
const currentSettings = ref("all");
const chartUnitInput = computed({
	get() {
		const unit = currentComponent.value?.chart_config?.unit;
		return unit && typeof unit === "object"
			? JSON.stringify(unit)
			: unit ?? "";
	},
	set(value) {
		const trimmedValue = value.trim();
		if (trimmedValue.startsWith("{")) {
			try {
				const parsedUnit = JSON.parse(trimmedValue);
				if (parsedUnit && typeof parsedUnit === "object" && !Array.isArray(parsedUnit)) {
					currentComponent.value.chart_config.unit = parsedUnit;
					return;
				}
			} catch {
				// Keep the in-progress JSON input editable until confirmation.
			}
		}
		currentComponent.value.chart_config.unit = value;
	},
});

const timeFromOptions = [
	"current",
	"static",
	"demo",
	"maintain",
	"day_start",
	"week_start",
	"month_start",
	"quarter_start",
	"year_start",
	"day_ago",
	"week_ago",
	"month_ago",
	"quarter_ago",
	"halfyear_ago",
	"year_ago",
	"custom",
];
const closedTimePresets = ["current", "static", "demo", "maintain"];
const dateOnlyPattern = /^\d{4}-\d{2}-\d{2}$/;

function formatLocalDate(date) {
	const year = date.getFullYear();
	const month = String(date.getMonth() + 1).padStart(2, "0");
	const day = String(date.getDate()).padStart(2, "0");
	return `${year}-${month}-${day}`;
}

const timeFromSelect = computed({
	get() {
		const timeFrom = currentComponent.value?.time_from;
		return dateOnlyPattern.test(timeFrom) ? "custom" : timeFrom;
	},
	set(value) {
		if (!currentComponent.value) return;
		if (value === "custom") {
			const today = formatLocalDate(new Date());
			currentComponent.value.time_from = today;
			currentComponent.value.time_to = today;
			return;
		}
		currentComponent.value.time_from = value;
		currentComponent.value.time_to = closedTimePresets.includes(value)
			? ""
			: "now";
	},
});
const tempInputStorage = ref({
	link: "",
	contributor: "",
	chartColor: "#000000",
	historyColor: "#000000",
});

const pendingJobs = ref(loadPendingJobs());
const pollingIntervals = {};

function loadPendingJobs() {
	try {
		return JSON.parse(
			localStorage.getItem("ai_summary_pending_jobs") || "{}",
		);
	} catch {
		return {};
	}
}

function persistPendingJobs() {
	localStorage.setItem(
		"ai_summary_pending_jobs",
		JSON.stringify(pendingJobs.value),
	);
}

function getJobKey(city, index, type) {
	return `${city}-${index}-${type}`;
}

const isSuperAd = computed(() => {
	return authStore.user.is_admin && !authStore.isso_token && authStore.token;
});

// 個別判斷 chart / map 是否正在更新中
function isTypeUpdating(type) {
	if (!currentComponent.value) return false;
	const key = getJobKey(
		currentComponent.value.city,
		currentComponent.value.index,
		type,
	);
	return !!pendingJobs.value[key];
}

function handleConfirm() {
	const unit = currentComponent.value?.chart_config?.unit;
	if (typeof unit === "string" && unit.trim().startsWith("{")) {
		try {
			const parsedUnit = JSON.parse(unit);
			if (!parsedUnit || typeof parsedUnit !== "object" || Array.isArray(parsedUnit)) {
				throw new Error("資料單位格式錯誤");
			}
			currentComponent.value.chart_config.unit = parsedUnit;
		} catch {
			dialogStore.showNotification(
				"fail",
				"資料單位格式錯誤，請輸入有效的 JSON 物件",
			);
			return;
		}
	}
	if (timeFromSelect.value === "custom") {
		const { time_from, time_to } = currentComponent.value;
		if (
			!dateOnlyPattern.test(time_from) ||
			!dateOnlyPattern.test(time_to)
		) {
			dialogStore.showNotification("fail", "請填寫自訂資料區間的起訖日期");
			return;
		}
		if (time_from > time_to) {
			dialogStore.showNotification("fail", "起始日不可晚於結束日");
			return;
		}
	}
	adminStore.updateComponent(props.searchParams);
	handleClose();
}

function handleClose() {
	currentSettings.value = "all";
	dialogStore.hideAllDialogs();
	adminStore.currentComponent = null;
}

async function handleRenewAiSummary(type) {
	const { city } = currentComponent.value;
	const { index } = currentComponent.value;
	const key = getJobKey(city, index, type);

	if (pendingJobs.value[key]) return; // 已經在跑，防重複點擊

	try {
		const res = await http.post("/component/ai-summary/trigger", {
			index,
			city,
			type,
		});

		if (res?.data) {
			pendingJobs.value[key] = {
				dag_run_id: res.data.dag_run_id,
				conf: { ...res.data.conf, type },
			};
			persistPendingJobs();
			startPolling(key);
		}
	} catch (e) {
		console.error("觸發 AI 摘要更新任務失敗", e);
	}
}

function startPolling(key) {
	if (pollingIntervals[key]) return;

	pollingIntervals[key] = setInterval(async () => {
		const job = pendingJobs.value[key];
		if (!job) return stopPolling(key); // 資料被清掉了(例如另一個分頁清除)，保險起見停止

		try {
			const statusRes = await http.get(
				`/component/ai-summary/status/${encodeURIComponent(job.dag_run_id)}`,
			);
			const state = statusRes?.data?.state;

			if (state === "success" || state === "failed") {
				stopPolling(key);
				delete pendingJobs.value[key];
				persistPendingJobs();

				if (state === "success") {
					const isCurrent =
						currentComponent.value &&
						getJobKey(
							currentComponent.value.city,
							currentComponent.value.index,
							job.conf.type,
						) === key;
					if (isCurrent) {
						refreshSummaries(job.conf.city, job.conf.index);
					}
				}
			}
		} catch (e) {
			console.error("查詢 AI 摘要任務狀態失敗", e);
		}
	}, 5000);
}

function stopPolling(key) {
	clearInterval(pollingIntervals[key]);
	delete pollingIntervals[key];
}

let responseForChart = ref(null);
let responseForMap = ref(null);

async function refreshSummaries(city, index) {
	// 先清空，避免短暫顯示或錯誤時殘留上一個組件的內容
	responseForChart.value = null;
	responseForMap.value = null;

	try {
		responseForChart.value = await http.get("/component/ai-summary", {
			params: { index, city, type: "chart" },
		});
	} catch (e) {
		console.error("取得圖表 AI 摘要失敗", e);
		responseForChart.value = null;
	}

	try {
		responseForMap.value = await http.get("/component/ai-summary", {
			params: { index, city, type: "map" },
		});
	} catch (e) {
		console.error("取得地圖 AI 摘要失敗", e);
		responseForMap.value = null;
	}
}

watch(
	() => currentComponent.value,
	async (newVal) => {
		if (!newVal) return;

		if (/^\d{4}-\d{2}-\d{2}T/.test(newVal.time_from || "")) {
			newVal.time_from = newVal.time_from.slice(0, 10);
		}
		if (/^\d{4}-\d{2}-\d{2}T/.test(newVal.time_to || "")) {
			newVal.time_to = newVal.time_to.slice(0, 10);
		}

		["chart", "map"].forEach((type) => {
			const key = getJobKey(newVal.city, newVal.index, type);
			if (pendingJobs.value[key]) {
				startPolling(key);
			}
		});

		await refreshSummaries(newVal.city, newVal.index);
	},
	{ immediate: true },
);

onBeforeUnmount(() => {
	Object.keys(pollingIntervals).forEach(stopPolling);
});
</script>

<template>
  <DialogContainer
    :dialog="`adminComponentSettings`"
    @on-close="handleClose"
  >
    <div class="admincomponentsettings">
      <div class="admincomponentsettings-header">
        <h2>組件設定</h2>
        <button @click="handleConfirm">
          確定更改
        </button>
      </div>
      <div class="admincomponentsettings-tabs">
        <button
          :class="{ active: currentSettings === 'all' }"
          @click="currentSettings = 'all'"
        >
          整體
        </button>
        <button
          :class="{ active: currentSettings === 'chart' }"
          @click="currentSettings = 'chart'"
        >
          圖表
        </button>
        <button
          v-if="currentComponent.history_config !== null"
          :class="{ active: currentSettings === 'history' }"
          @click="currentSettings = 'history'"
        >
          歷史軸
        </button>
        <button
          v-if="currentComponent.map_config[0] !== null"
          :class="{ active: currentSettings === 'map' }"
          @click="currentSettings = 'map'"
        >
          地圖
        </button>
      </div>
      <div class="admincomponentsettings-content">
        <div class="admincomponentsettings-settings">
          <div
            v-if="currentSettings === 'all'"
            class="admincomponentsettings-settings-items"
          >
            <label>組件名稱* ({{
              currentComponent.name.length
            }}/10)</label>
            <input
              v-model="currentComponent.name"
              type="text"
              :minlength="1"
              :maxlength="15"
              required
              disabled
            >
            <div class="two-block">
              <label>組件 ID</label>
              <label>組件 Index</label>
            </div>
            <div class="two-block">
              <input
                type="text"
                :value="currentComponent.id"
                disabled
              >
              <input
                type="text"
                :value="currentComponent.index"
                disabled
              >
            </div>
            <label>資料來源*</label>
            <input
              v-model="currentComponent.source"
              type="text"
              :minlength="1"
              :maxlength="12"
              required
            >
            <label>更新頻率* (0 = 不定期更新)</label>
            <div class="two-block">
              <input
                v-model="currentComponent.update_freq"
                type="number"
                :min="0"
                :max="31"
                required
              >
              <select v-model="currentComponent.update_freq_unit">
                <option value="minute" />
                <option value="hour">
                  時
                </option>
                <option value="day">
                  天
                </option>
                <option value="week">
                  週
                </option>
                <option value="month">
                  月
                </option>
                <option value="year">
                  年
                </option>
              </select>
            </div>
            <label>資料區間</label>
            <div
              :class="
                timeFromSelect === 'custom'
                  ? 'custom-time-block'
                  : 'three-block'
              "
            >
              <select v-model="timeFromSelect">
                <option
                  v-for="time in timeFromOptions"
                  :key="time"
                  :value="time"
                >
                  {{ timeTerms[time] }}
                </option>
              </select>
              <template v-if="timeFromSelect === 'custom'">
                <input
                  v-model="currentComponent.time_from"
                  type="date"
                  required
                >
                <div class="time-separator">
                  至
                </div>
                <input
                  v-model="currentComponent.time_to"
                  type="date"
                  :min="currentComponent.time_from"
                  required
                >
              </template>
              <template v-else>
                <div class="time-separator">
                  至
                </div>
                <input
                  :value="
                    currentComponent.time_to === 'now'
                      ? '現在'
                      : 'N/A'
                  "
                  disabled
                >
              </template>
            </div>
            <label required>組件簡述* ({{
              currentComponent.short_desc.length
            }}/50)</label>
            <textarea
              v-model="currentComponent.short_desc"
              :minlength="1"
              :maxlength="50"
              required
            />
            <label>組件詳述* ({{
              currentComponent.long_desc.length
            }}/100)</label>
            <textarea
              v-model="currentComponent.long_desc"
              :minlength="1"
              :maxlength="100"
              required
            />
            <label>範例情境* ({{
              currentComponent.use_case.length
            }}/100)</label>
            <textarea
              v-model="currentComponent.use_case"
              :minlength="1"
              :maxlength="100"
              required
            />
            <label>資料連結</label>
            <InputTags
              :tags="currentComponent.links"
              @deletetag="
                (index) => {
                  currentComponent.links.splice(index, 1);
                }
              "
              @updatetagorder="
                (updatedTags) => {
                  currentComponent.links = updatedTags;
                }
              "
            />
            <input
              v-model="tempInputStorage.link"
              type="text"
              :minlength="1"
              @keypress.enter="
                () => {
                  if (tempInputStorage.link.length > 0) {
                    currentComponent.links.push(
                      tempInputStorage.link,
                    );
                    tempInputStorage.link = '';
                  }
                }
              "
            >
            <label>貢獻者</label>
            <InputTags
              :tags="currentComponent.contributors"
              @deletetag="
                (index) => {
                  currentComponent.contributors.splice(
                    index,
                    1,
                  );
                }
              "
              @updatetagorder="
                (updatedTags) => {
                  currentComponent.contributors = updatedTags;
                }
              "
            />
            <input
              v-model="tempInputStorage.contributor"
              type="text"
              @keypress.enter="
                () => {
                  if (
                    tempInputStorage.contributor.length > 0
                  ) {
                    currentComponent.contributors.push(
                      tempInputStorage.contributor,
                    );
                    tempInputStorage.contributor = '';
                  }
                }
              "
            >
            <div class="enable_ai_summary">
              <label>是否開啟 AI 摘要功能</label>
              <label class="toggle-switch">
                <input
                  v-model="currentComponent.enable_ai_summary"
                  type="checkbox"
                >
                <span class="toggle-switch-slider" />
              </label>
            </div>
            <div
              v-if="isSuperAd"
              class="refresh_ai_summary"
            >
              <label>組件圖表 AI 摘要刷新</label>
              <button
                :disabled="isTypeUpdating('chart')"
                @click="handleRenewAiSummary('chart')"
              >
                {{
                  isTypeUpdating("chart")
                    ? "更新中…"
                    : "點擊刷新"
                }}
              </button>
            </div>
            <div class="ai_summary_preview">
              <label>目前組件圖表 AI 摘要內容</label>
              <div class="ai_summary_preview-content">
                {{
                  responseForChart?.data.data.result ||
                    "無資料"
                }}
              </div>
            </div>
            <div
              v-if="isSuperAd"
              class="refresh_ai_summary"
            >
              <label>組件地圖 AI 摘要刷新</label>
              <button
                :disabled="isTypeUpdating('map')"
                @click="handleRenewAiSummary('map')"
              >
                {{
                  isTypeUpdating("map")
                    ? "更新中…"
                    : "點擊刷新"
                }}
              </button>
            </div>
            <div class="ai_summary_preview">
              <label>目前組件地圖 AI 摘要內容</label>
              <div class="ai_summary_preview-content">
                {{
                  responseForMap?.data.data.result || "無資料"
                }}
              </div>
            </div>
          </div>
          <div
            v-else-if="currentSettings === 'chart'"
            class="admincomponentsettings-settings-items"
          >
            <label>圖表資料型態</label>
            <select
              :value="currentComponent.query_type"
              disabled
            >
              <option value="two_d">
                二維資料
              </option>
              <option value="three_d">
                三維資料
              </option>
              <option value="time">
                時間序列資料
              </option>
              <option value="percent">
                百分比資料
              </option>
              <option value="map_legend">
                圖例資料
              </option>
              <option value="bubble">
                四維資料（系列、X、Y、泡泡大小）
              </option>
              <option value="layered_flow">
                分層流向資料
              </option>
            </select>
            <label>資料單位</label>
            <input
              v-model="chartUnitInput"
              type="text"
              placeholder="次 或 {&quot;value&quot;:&quot;次&quot;,&quot;x&quot;:&quot;公里&quot;,&quot;y&quot;:&quot;次&quot;,&quot;y1&quot;:&quot;次&quot;,&quot;y2&quot;:&quot;人&quot;}"
            >
            <label>圖表類型*（限3種，依點擊順序排列）</label>
            <SelectButtons
              :tags="
                chartsPerDataType[currentComponent.query_type]
              "
              :selected="currentComponent.chart_config.types"
              :limit="3"
              @updatetagorder="
                (updatedTags) => {
                  currentComponent.chart_config.types =
                    updatedTags;
                }
              "
            />
            <label>圖表顏色</label>
            <InputTags
              :tags="currentComponent.chart_config.color"
              :color-data="true"
              @deletetag="
                (index) => {
                  currentComponent.chart_config.color.splice(
                    index,
                    1,
                  );
                }
              "
              @updatetagorder="
                (updatedTags) => {
                  currentComponent.chart_config.color =
                    updatedTags;
                }
              "
            />
            <input
              v-model="tempInputStorage.chartColor"
              type="color"
              class="admincomponentsettings-settings-inputcolor"
              @focusout="
                () => {
                  if (
                    tempInputStorage.chartColor.length === 7
                  ) {
                    currentComponent.chart_config.color.push(
                      tempInputStorage.chartColor,
                    );
                    tempInputStorage.chartColor = '#000000';
                  }
                }
              "
            >
            <div v-if="currentComponent.map_config[0] !== null">
              <label>地圖篩選</label>
              <textarea v-model="currentComponent.map_filter" />
            </div>
          </div>
          <div
            v-else-if="currentSettings === 'history'"
            class="admincomponentsettings-settings-items"
          >
            <label>歷史軸時間區間
              (依點擊順序排列，資料無法預覽)</label>
            <SelectButtons
              :tags="[
                'month_ago',
                'quarter_ago',
                'halfyear_ago',
                'year_ago',
                'twoyear_ago',
                'fiveyear_ago',
                'tenyear_ago',
              ]"
              :selected="currentComponent.history_config.range"
              :limit="5"
              @updatetagorder="
                (updatedTags) => {
                  currentComponent.history_config.range =
                    updatedTags;
                }
              "
            />
            <label>歷史軸顏色 (若無提供沿用圖表顏色)</label>
            <InputTags
              :tags="currentComponent.history_config.color"
              :color-data="true"
              @deletetag="
                (index) => {
                  currentComponent.history_config.color.splice(
                    index,
                    1,
                  );
                }
              "
              @updatetagorder="
                (updatedTags) => {
                  currentComponent.history_config.color =
                    updatedTags;
                }
              "
            />
            <input
              v-model="tempInputStorage.historyColor"
              type="color"
              class="admincomponentsettings-settings-inputcolor"
              @focusout="
                () => {
                  if (
                    tempInputStorage.historyColor.length ===
                    7
                  ) {
                    currentComponent.history_config.color.push(
                      tempInputStorage.historyColor,
                    );
                    tempInputStorage.historyColor =
                      '#000000';
                  }
                }
              "
            >
          </div>
          <div v-else-if="currentSettings === 'map'">
            <div
              v-for="(
                map_config, index
              ) in currentComponent.map_config"
              :key="map_config.index"
              class="admincomponentsettings-settings-items"
            >
              <hr v-if="index > 0">
              <label>地圖{{ index + 1 }} ID / Index</label>
              <div class="two-block">
                <input
                  :value="
                    currentComponent.map_config[index].id
                  "
                  disabled
                >
                <input
                  v-model="
                    currentComponent.map_config[index].index
                  "
                  :maxlength="30"
                  :minlength="1"
                  required
                >
              </div>

              <label>地圖{{ index + 1 }} 名稱* ({{
                currentComponent.map_config[index].title
                  .length
              }}/10)</label>
              <input
                v-model="
                  currentComponent.map_config[index].title
                "
                type="text"
                :minlength="1"
                :maxlength="10"
                required
              >
              <label>地圖{{ index + 1 }} 類型*</label>
              <select
                v-model="
                  currentComponent.map_config[index].type
                "
              >
                <option
                  v-for="(value, key) in mapTypes"
                  :key="key"
                  :value="key"
                >
                  {{ value }}
                </option>
              </select>
              <label>地圖{{
                index + 1
              }}
                預設變形（大小/圖示）</label>
              <div class="two-block">
                <select
                  v-model="
                    currentComponent.map_config[index].size
                  "
                  :disabled="
                    currentComponent.map_config[index]
                      .type === 'symbol-3d'
                  "
                >
                  <option :value="''">
                    無
                  </option>
                  <option value="small">
                    small (點圖)
                  </option>
                  <option value="big">
                    big (點圖)
                  </option>
                  <option value="wide">
                    wide (線圖)
                  </option>
                </select>
                <select
                  v-model="
                    currentComponent.map_config[index].icon
                  "
                  :disabled="
                    currentComponent.map_config[index]
                      .type === 'symbol-3d'
                  "
                >
                  <option :value="''">
                    無
                  </option>
                  <option value="heatmap">
                    heatmap (點圖)
                  </option>
                  <option value="dash">
                    dash (線圖)
                  </option>
                  <option value="metro">
                    metro (符號圖)
                  </option>
                  <option value="metro-density">
                    metro-density (符號圖)
                  </option>
                  <option value="triangle_green">
                    triangle_green (符號圖)
                  </option>
                  <option value="triangle_white">
                    triangle_white (符號圖)
                  </option>
                  <option value="youbike">
                    youbike (符號圖)
                  </option>
                  <option value="bus">
                    bus (符號圖)
                  </option>
                  <option value="cctv">
                    cctv (符號圖)
                  </option>
                </select>
              </div>
              <label>地圖{{ index + 1 }} Paint屬性</label>
              <textarea
                v-model="
                  currentComponent.map_config[index].paint
                "
              />
              <label>地圖{{ index + 1 }} Popup標籤</label>
              <textarea
                v-model="
                  currentComponent.map_config[index].property
                "
              />
            </div>
          </div>
        </div>
        <div class="admincomponentsettings-preview">
          <DashboardComponent
            v-if="
              currentSettings === 'all' ||
                currentSettings === 'chart'
            "
            :key="`${currentComponent.index}-${currentComponent.chart_config.color}-${currentComponent.chart_config.types}`"
            :config="JSON.parse(JSON.stringify(currentComponent))"
            :active-city="currentComponent.city"
            :city-tag="
              contentStore.cityManager.getTagList(
                currentComponent.city,
              )
            "
            mode="large"
          />
          <div
            v-else-if="currentSettings === 'history'"
            :style="{ width: '300px' }"
          >
            <HistoryChart
              :key="`${currentComponent.index}-${currentComponent.history_config.color}`"
              :chart_config="currentComponent.chart_config"
              :series="currentComponent.history_data"
              :history_config="
                JSON.parse(
                  JSON.stringify(
                    currentComponent.history_config,
                  ),
                )
              "
            />
          </div>
          <div
            v-else-if="currentSettings === 'map'"
            index="componentsettings"
          >
            預覽功能 Coming Soon
          </div>
        </div>
      </div>
    </div>
  </DialogContainer>
</template>

<style scoped lang="scss">
.admincomponentsettings {
	width: 750px;
	height: 500px;

	@media (max-width: 770px) {
		display: none;
	}
	@media (max-height: 520px) {
		display: none;
	}

	&-header {
		display: flex;
		justify-content: space-between;

		button {
			display: flex;
			align-items: center;
			justify-self: baseline;
			padding: 2px 4px;
			border-radius: 5px;
			background-color: var(--color-highlight);
			font-size: var(--font-ms);
		}
	}

	&-content {
		height: calc(100% - 70px);
		display: grid;
		grid-template-columns: 1fr 350px;
	}

	&-tabs {
		height: 30px;
		display: flex;
		align-items: center;
		margin-top: var(--font-s);

		button {
			width: 70px;
			height: 30px;
			border-radius: 5px 5px 0px 0px;
			background-color: var(--color-border);
			font-size: var(--font-m);
			color: var(--color-text);
			cursor: pointer;
			transition: background-color 0.2s;

			&:hover {
				background-color: var(--color-complement-text);
			}
		}
		.active {
			background-color: var(--color-complement-text);
		}
	}

	&-settings {
		padding: 0 0.5rem 0.5rem 0.5rem;
		margin-right: var(--font-ms);
		border-radius: 0px 5px 5px 5px;
		border: solid 1px var(--color-border);
		overflow-y: scroll;

		label {
			margin: 8px 0 4px;
			font-size: var(--font-s);
			color: var(--color-complement-text);
		}

		.two-block {
			display: grid;
			grid-template-columns: 1fr 1fr;
			column-gap: 0.5rem;
		}
		.three-block {
			display: grid;
			grid-template-columns: 1fr 2rem 1fr;
			column-gap: 0.5rem;
		}

		.custom-time-block {
			display: grid;
			grid-template-columns: 1fr 2rem 1fr;
			column-gap: 0.5rem;
			row-gap: 0.5rem;
			align-items: center;

			select {
				grid-column: 1 / -1;
			}

			input[type="date"]::-webkit-calendar-picker-indicator {
				filter: invert(1);
				cursor: pointer;
			}
		}
		.time-separator {
			display: flex;
			align-items: center;
			justify-content: center;
		}

		&-items {
			display: flex;
			flex-direction: column;

			hr {
				margin: var(--font-ms) 0 0.5rem;
				border: none;
				border-bottom: dashed 1px var(--color-complement-text);
			}
		}

		&-inputcolor {
			width: 140px;
			height: 40px;
			appearance: none;
			display: flex;
			justify-content: center;
			align-items: center;
			padding: 0;
			outline: none;
			cursor: pointer;

			&::-webkit-color-swatch {
				border: none;
				border-radius: 5px;
			}
			&::-moz-color-swatch {
				border: none;
			}
			&:before {
				content: "選擇顏色";
				position: absolute;
				display: block;
				border-radius: 5px;
				font-size: var(--font-ms);
				color: var(--color-complement-text);
			}
			&:focus:before {
				content: "點擊空白處確認";
				text-shadow: 0px 0px 1px black;
			}
		}

		&::-webkit-scrollbar {
			width: 4px;
		}
		&::-webkit-scrollbar-thumb {
			background-color: rgba(136, 135, 135, 0.5);
			border-radius: 4px;
		}
		&::-webkit-scrollbar-thumb:hover {
			background-color: rgba(136, 135, 135, 1);
		}
	}

	&-preview {
		display: flex;
		flex-direction: column;
		justify-content: center;
		align-items: center;
		border-radius: 5px;
		border: solid 1px var(--color-border);
	}
}

.enable_ai_summary {
	margin-top: 0.5rem;
	display: flex;
	flex-direction: column;
	gap: 0.5rem;
	label {
		margin: 0;
	}
}

.toggle-switch {
	position: relative;
	display: inline-block;
	width: 40px;
	height: 22px;
	flex-shrink: 0;

	input {
		opacity: 0;
		width: 0;
		height: 0;

		&:checked + .toggle-switch-slider {
			background-color: var(--color-highlight);
		}

		&:checked + .toggle-switch-slider:before {
			transform: translateX(18px);
		}

		&:focus-visible + .toggle-switch-slider {
			outline: 2px solid var(--color-highlight);
			outline-offset: 2px;
		}
	}

	&-slider {
		position: absolute;
		cursor: pointer;
		top: 0;
		left: 0;
		right: 0;
		bottom: 0;
		background-color: var(--color-border);
		transition: background-color 0.2s;
		border-radius: 22px;

		&:before {
			position: absolute;
			content: "";
			height: 16px;
			width: 16px;
			left: 3px;
			bottom: 3px;
			background-color: white;
			transition: transform 0.2s;
			border-radius: 50%;
		}
	}
}

.refresh_ai_summary {
	margin: 0.5rem 0;
	display: flex;
	flex-direction: column;
	gap: 0.5rem;
	button {
		width: fit-content;
		padding: 2px 6px;
		border-radius: 5px;
		background-color: var(--color-highlight);

		&:disabled {
			background-color: var(--color-border);
			color: var(--color-complement-text);
			cursor: not-allowed;
			opacity: 0.6;
		}
	}
}

.ai_summary_preview {
	margin-top: 0.5rem;
	display: flex;
	flex-direction: column;
	gap: 0.25rem;

	label {
		margin: 0;
	}

	&-content {
		max-height: 120px;
		overflow-y: auto;
		padding: 0.5rem;
		border-radius: 5px;
		background-color: var(--color-border);
		font-size: var(--font-ms);
		color: darken(white, 30%);
		line-height: 1.5;
		white-space: pre-wrap;
		word-break: break-word;

		&::-webkit-scrollbar {
			width: 4px;
		}
		&::-webkit-scrollbar-thumb {
			background-color: rgba(136, 135, 135, 0.5);
			border-radius: 4px;
		}
	}
}
</style>
