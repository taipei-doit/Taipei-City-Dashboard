import { ref, watch } from "vue";
import { defineStore, storeToRefs } from "pinia";
import http from "../router/axios";
import { useAuthStore } from "./authStore";

export const useChatStore = defineStore("chat", () => {
	const authStore = useAuthStore();
	const { user } = storeToRefs(authStore);

	// 預設訊息
	const defaultChatData = [
		{
			id: 1,
			role: "bot",
			isDefault: true,
			content:
				"您好，我是【臺北城市儀表板】小幫手，很高興為您服務！\n 您可以： \n\n • 點擊左側既有的儀表板主題，快速查看各主題內容 \n • 輸入您感興趣的主題描述，我會推薦相關組件，並協助組建最適合的儀表板 \n • 點擊推薦組件清單中的主題按鈕，即可前往查看該主題儀表板  \n\n 如果有想了解的內容，歡迎直接告訴我，我會盡力協助！\n\n 📩 聯絡信箱：tuic@gov.taipei \n 🏢 臺北大數據中心 \n\n",
		},
	];

	const recommendComponents = ref(null);

	// 儲存組件對應主題
	const compToDashIndexMap = ref({});

	// 近一月對話列表與目前開啟的對話
	const chatSessionList = ref([]);
	const activeChatSession = ref(
		sessionStorage.getItem("activeChatSession") || null,
	);

	// 從 sessionStorage 讀取
	const savedChatData = JSON.parse(sessionStorage.getItem("chatData")) || [];

	// 拼接預設訊息 + sessionStorage 的聊天紀錄
	const chatData = ref([...defaultChatData, ...savedChatData]);

	const unescapeHtml = (value) =>
		String(value)
			.replace(/&#34;/g, '"')
			.replace(/&#39;/g, "'")
			.replace(/&lt;/g, "<")
			.replace(/&gt;/g, ">")
			.replace(/&amp;/g, "&");

	const decodeAnswer = (answer) => {
		const raw = unescapeHtml(answer);
		const text = raw.trim();
		const isJsonText =
			(text.startsWith("[") && text.endsWith("]")) ||
			(text.startsWith("{") && text.endsWith("}")) ||
			(text.startsWith('"') && text.endsWith('"'));

		if (!isJsonText) {
			return { kind: "string", value: raw };
		}

		try {
			return { kind: "json", value: JSON.parse(text) };
		} catch {
			return { kind: "string", value: raw };
		}
	};

	const themeDashboardKeys = ["taipei", "metrotaipei"];

	// 回傳清冊的 city 必須出現在同一個城市的主題儀表板。台北組件只看台北主題，雙北組件只看雙北主題。
	const isOnThemeDashboard = (component, dashMap) => {
		const city = component?.city;
		if (!themeDashboardKeys.includes(city)) return false;

		const dashboards = Array.isArray(dashMap?.[city]) ? dashMap[city] : [];
		return dashboards.some((dash) =>
			(Array.isArray(dash?.components) ? dash.components : []).includes(
				component.id,
			),
		);
	};

	const keepThemeDashboardComponents = (compList, dashMap) => {
		if (!Array.isArray(compList)) return [];
		if (!dashMap) return compList;
		return compList.filter((item) => isOnThemeDashboard(item, dashMap));
	};

	const applyDashboardMap = (compList, dashMap) => {
		if (!dashMap || !Array.isArray(compList)) return;

		compList.forEach((comp) => {
			const matched = [];

			Object.entries(dashMap).forEach(([city, cityDashboards]) => {
				if (!Array.isArray(cityDashboards)) return;

				cityDashboards.forEach((dash) => {
					const componentIds = Array.isArray(dash?.components)
						? dash.components
						: [];
					if (componentIds.includes(comp.id)) {
						// 避免同名主題重複加入
						if (
							!matched.some(
								(item) =>
									item.index === dash.index &&
									item.city === city,
							)
						) {
							matched.push({
								name: dash.name,
								index: dash.index,
								city: city,
							});
						}
					}
				});
			});

			compToDashIndexMap.value[comp.id] = matched;
		});
	};

	// 初始化時重建 compToDashIndexMap
	const rebuildCompToDashIndexMap = async () => {
		try {
			const dashboards = await http.get(`/dashboard/`);
			const dashMap = dashboards.data.data;
			chatData.value = chatData.value.flatMap((msg) => {
				if (!msg.relations?.length) return [msg];
				const relations = keepThemeDashboardComponents(
					msg.relations,
					dashMap,
				);
				if (!relations.length) return [];
				return [{ ...msg, relations }];
			});
			applyDashboardMap(
				chatData.value.flatMap((msg) => msg.relations || []),
				dashMap,
			);
		} catch (error) {
			console.error("rebuildCompToDashIndexMap error:", error);
		}
	};

	// 有舊資料才重建
	if (savedChatData.length > 0) {
		rebuildCompToDashIndexMap();
	}

	// 監聽 chatData 的變化，自動同步到 sessionStorage
	watch(
		chatData,
		(newVal) => {
			// 只存使用者與機器人的聊天訊息，不存重複的預設訊息
			const userBotMessages = newVal
				.filter((item) => !item.isDefault)
				.map((item) => {
					const copy = { ...item };
					delete copy.typewriter;
					return copy;
				});
			sessionStorage.setItem("chatData", JSON.stringify(userBotMessages));
		},
		{ deep: true },
	);

	watch(activeChatSession, (session) => {
		if (session) {
			sessionStorage.setItem("activeChatSession", session);
		} else {
			sessionStorage.removeItem("activeChatSession");
		}
	});

	const ANALYSIS_STATUS = [
		"正在分析您的提問",
		"正與儀表板組件比對中",
		"準備顯示分析比對成果",
	];
	const STATUS_STEP_MS = 1400;

	const queryStatus = ref("");
	const queryPending = ref(false);
	let querySerial = 0;

	const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

	const clearQueryStatus = () => {
		querySerial += 1;
		queryStatus.value = "";
		queryPending.value = false;
	};

	const addChatData = (newChatData) => {
		chatData.value.push({
			id: chatData.value.length + 1,
			isDefault: false,
			...newChatData,
		});
	};

	// 取得近一月對話列表
	const getChatSessionList = async () => {
		try {
			const response = await http.get("/chatlog/session");
			const sessionListRaw = response.data?.data || [];
			const oneMonthAgo = Date.now() - 30 * 24 * 60 * 60 * 1000;

			chatSessionList.value = sessionListRaw
				.filter(
					(item) =>
						new Date(item.created_at).getTime() >= oneMonthAgo,
				)
				.sort(
					(a, b) =>
						new Date(b.created_at).getTime() -
						new Date(a.created_at).getTime(),
				);
		} catch (error) {
			console.error("getChatSessionList error:", error);
		}
	};

	// 取得指定對話的訊息，並還原成目前聊天內容
	const getChatSessionDetail = async (sessionName) => {
		try {
			const response = await http.get(
				`/chatlog/session/${sessionName}`,
			);
			const logs = [...(response.data?.data || [])].sort(
				(a, b) =>
					new Date(a.created_at) - new Date(b.created_at) ||
					a.id - b.id,
			);

			chatData.value = [...defaultChatData];
			const components = [];
			let dashMap = null;
			try {
				const dashboards = await http.get(`/dashboard/`);
				dashMap = dashboards.data.data;
			} catch (error) {
				console.error("getChatSessionDetail dashboards error:", error);
			}

			logs.forEach((item) => {
				if (item.question) {
					addChatData({
						role: "user",
						content: unescapeHtml(item.question),
					});
				}

				if (
					!item.answer ||
					item.answer === "null" ||
					item.answer === "[]"
				) {
					return;
				}

				const decoded = decodeAnswer(item.answer);
				const answerText =
					decoded.kind === "string" || typeof decoded.value === "string"
						? decoded.value
						: "";

				if (answerText) {
					if (item.question === "建立儀表板") {
						addChatData({
							role: "bot",
							content: answerText,
						});
					}
					return;
				}

				if (
					decoded.kind === "json" &&
					Array.isArray(decoded.value) &&
					decoded.value.length > 0
				) {
					const relations = keepThemeDashboardComponents(
						[...decoded.value].sort((a, b) => b.score - a.score),
						dashMap,
					);
					if (!relations.length) return;
					components.push(...relations);
					addChatData({
						role: "bot",
						button: [{ id: 1, text: "建立儀表板" }],
						content:
							"您好 😊 \n 以下是根據您的問題，自動為您推薦的「組件清單」。您可以將這些組件整批加入「個人儀表板」，方便日後快速查看與使用。\n",
						relations,
					});
				}
			});

			if (components.length > 0 && dashMap) {
				applyDashboardMap(components, dashMap);
			}
		} catch (error) {
			console.error("getChatSessionDetail error:", error);
		}
	};

	const resolveSessionName = () => {
		const d = new Date();
		const todayId =
			d.getFullYear() +
			String(d.getMonth() + 1).padStart(2, "0") +
			String(d.getDate()).padStart(2, "0");
		return activeChatSession.value || `session_${todayId}`;
	};

	const openChatSession = async (session) => {
		clearQueryStatus();
		activeChatSession.value = session;
		if (!session) {
			chatData.value = [...defaultChatData];
			return;
		}
		await getChatSessionDetail(session);
	};

	const fetchRecommendations = async (query, serial) => {
		const stillCurrent = () => serial === querySerial;
		recommendComponents.value = [];
		const sessionName = resolveSessionName();

		try {
			const response = await http.post(
				"/vector/component",
				new URLSearchParams({
					query,
					limit: 10,
					score: 0.8,
					session: sessionName,
				}),
				{
					headers: {
						"Content-Type": "application/x-www-form-urlencoded",
					},
				},
			);

			if (!stillCurrent()) return null;

			if (!activeChatSession.value) {
				activeChatSession.value = sessionName;
			}

			const dashboards = await http.get(`/dashboard/`);
			if (!stillCurrent()) return null;

			const dashMap = dashboards.data.data;
			const compList = keepThemeDashboardComponents(
				response.data.data,
				dashMap,
			);

			applyDashboardMap(compList, dashMap);

			if (compList.length > 0) {
				recommendComponents.value = compList;
			}

			// 去除重複項目存到 result
			const result = Array.from(
				recommendComponents.value
					.reduce((map, item) => {
						const key = item.index;
						const exist = map.get(key);

						// 如果還沒放過，直接放
						if (!exist) {
							map.set(key, item);
							return map;
						}

						// 如果已存在，但現在的是 metrotaipei，就覆蓋
						if (item.city === "metrotaipei") {
							map.set(key, item);
						}

						return map;
					}, new Map())
					.values(),
			);
			recommendComponents.value = result;

			if (!result.length) return null;

			return [...result].sort((a, b) => b.score - a.score);
		} catch (error) {
			console.error("VectorAnalysisError :", error);
			return null;
		}
	};

	const playAnalysisStatus = async (serial) => {
		await delay(STATUS_STEP_MS);
		for (let index = 1; index < ANALYSIS_STATUS.length; index += 1) {
			if (serial !== querySerial) return;
			queryStatus.value = ANALYSIS_STATUS[index];
			await delay(STATUS_STEP_MS);
		}
	};

	const addQueryData = async (newChatData) => {
		if (queryPending.value) return;

		const serial = ++querySerial;
		const stillCurrent = () => serial === querySerial;

		chatData.value.push({
			id: chatData.value.length + 1,
			isDefault: false,
			...newChatData,
		});

		queryPending.value = true;
		queryStatus.value = ANALYSIS_STATUS[0];

		const [topK] = await Promise.all([
			fetchRecommendations(newChatData.content, serial),
			playAnalysisStatus(serial),
		]);

		if (!stillCurrent()) return;

		queryStatus.value = "";
		queryPending.value = false;

		if (topK?.length > 0) {
			chatData.value.push({
				id: chatData.value.length + 1,
				role: "bot",
				isDefault: false,
				typewriter: true,
				button: [{ id: 1, text: "建立儀表板" }],
				content: `您好 😊 \n 以下是根據您的問題，自動為您推薦的「組件清單」。您可以將這些組件整批加入「個人儀表板」，方便日後快速查看與使用。\n`,
				relations: topK,
			});
			chatData.value.push({
				id: chatData.value.length + 1,
				role: "bot",
				isDefault: false,
				typewriter: true,
				content: `若您有任何新的查詢或想深入探索的內容，都可以隨時在對話框告訴我～\n 我很樂意再協助您 💬✨`,
			});
		} else {
			chatData.value.push({
				id: chatData.value.length + 1,
				role: "bot",
				isDefault: false,
				typewriter: true,
				content: `很抱歉，您提供的描述沒有相似組件，請繼續提問 ! `,
			});
		}

		// 問答紀錄由 /vector/component 在後端寫入，這裡只更新近一月對話列表
		if (stillCurrent() && user.value?.user_id) {
			await getChatSessionList();
		}
	};

	const saveChatLog = async (question, answer) => {
		try {
			const formData = new FormData();
			const sessionName = resolveSessionName();

			formData.append("session", sessionName);
			formData.append("question", question);
			formData.append("answer", answer);

			await http.post("/chatlog/", formData, {
				headers: {
					"Content-Type": "multipart/form-data",
				},
			});

			if (!activeChatSession.value) {
				activeChatSession.value = sessionName;
			}
			return true;
		} catch (error) {
			console.error("saveChatLog error:", error);
			return false;
		}
	};

	return {
		chatData,
		compToDashIndexMap,
		chatSessionList,
		activeChatSession,
		queryStatus,
		queryPending,
		addChatData,
		addQueryData,
		saveChatLog,
		getChatSessionList,
		openChatSession,
	};
});
