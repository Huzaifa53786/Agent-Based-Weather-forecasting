import sys
import tomllib
from pathlib import Path

import pandas as pd
import streamlit as st


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from agentweather.agents import run_weather_agents
from agentweather.live_air_quality import fetch_live_air_quality
from agentweather.live_weather import fetch_live_weather


with (ROOT / "config" / "project.toml").open("rb") as config_file:
    PROJECT_CONFIG = tomllib.load(config_file)

MAX_AQI_AGE_HOURS = float(PROJECT_CONFIG["aqi"]["max_input_age_hours"])


st.set_page_config(
    page_title="AgentWeather — Karachi",
    page_icon=":material/wb_sunny:",
    layout="wide",
)


@st.cache_data(ttl="15m", show_spinner="Loading Karachi weather...")
def load_live_weather():
    return fetch_live_weather()


@st.cache_data(ttl="5m", show_spinner="Loading Karachi station AQI...")
def load_live_air_quality():
    return fetch_live_air_quality()


def compass_direction(degrees):
    directions = [
        "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
        "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
    ]
    index = int((degrees + 11.25) // 22.5) % 16
    return directions[index]


def render_line_chart(data, column, unit, alt_text):
    chart_data = data[["time_pk", column]].copy()

    st.echarts_chart(
        {
            "dataset": {"source": chart_data},
            "tooltip": {
                "trigger": "axis",
                "valueFormatter": f"%.1f {unit}",
            },
            "xAxis": {
                "type": "category",
                "axisLabel": {"hideOverlap": True},
            },
            "yAxis": {
                "type": "value",
                "name": unit,
            },
            "series": [
                {
                    "type": "line",
                    "showSymbol": False,
                    "encode": {"x": "time_pk", "y": column},
                }
            ],
        },
        height=280,
        alt=alt_text,
    )


with st.sidebar:
    st.subheader("Data controls")
    st.caption("Weather is cached for 15 minutes; air quality for 5 minutes.")

    if st.button(
        "Refresh live data",
        icon=":material/refresh:",
        width="stretch",
    ):
        load_live_weather.clear()
        load_live_air_quality.clear()
        st.rerun()


st.title("Karachi weather forecast", icon=":material/wb_sunny:", anchor=False)
st.caption("Current conditions, hourly weather, and station-level air quality")


try:
    weather_current, weather_forecast = load_live_weather()
except Exception as exc:
    st.error(
        f"Could not load the live weather feed: {exc}",
        title="Weather data unavailable",
    )
    st.stop()


try:
    air_current, air_forecast = load_live_air_quality()
    air_error = None
except Exception as exc:
    air_current = None
    air_forecast = None
    air_error = str(exc)


now_utc = pd.Timestamp.now(tz="UTC")

weather_time = pd.Timestamp(weather_current["timestamp_utc"])
weather_age_minutes = max(
    0.0,
    (now_utc - weather_time).total_seconds() / 60.0,
)
weather_time_local = weather_time.tz_convert("Asia/Karachi")

if weather_age_minutes <= 60:
    st.success(
        f"Weather feed time: {weather_time_local:%d %b %Y, %H:%M} PKT "
        f"({weather_age_minutes:.0f} minutes old)"
    )
else:
    st.warning(
        f"The newest weather conditions are {weather_age_minutes / 60:.1f} "
        "hours old. Check the feed before treating them as current."
    )

st.caption(
    "Weather is Open-Meteo provider model output for Karachi coordinates; "
    "it is not a local station measurement or the output of the NASA POWER-trained models."
)


precipitation_interval = max(1, weather_current["interval_seconds"] // 60)
wind_direction = weather_current["wind_direction_10m_deg"]

with st.grid(3, gap="medium"):
    st.metric(
        "Temperature",
        f"{weather_current['temperature_2m_c']:.1f} °C",
        border=True,
    )
    st.metric(
        "Relative humidity",
        f"{weather_current['relative_humidity_2m_pct']:.0f}%",
        border=True,
    )
    st.metric(
        "Wind speed",
        f"{weather_current['wind_speed_10m_ms']:.1f} m/s",
        border=True,
    )
    st.metric(
        "Wind direction",
        f"{wind_direction:.0f}° {compass_direction(wind_direction)}",
        border=True,
    )
    st.metric(
        f"Precipitation · last {precipitation_interval} min",
        f"{weather_current['precipitation_mm']:.2f} mm",
        border=True,
    )
    st.metric(
        "Surface pressure",
        f"{weather_current['surface_pressure_hpa']:.1f} hPa",
        border=True,
    )


st.header("Station-level PM2.5 and AQI")

if air_error:
    st.warning(
        f"OpenAQ data is temporarily unavailable: {air_error}",
        title="Air quality data unavailable",
    )
else:
    latest_available = pd.Timestamp(air_current["latest_available_utc"])
    air_age_hours = max(
        0.0,
        (now_utc - latest_available).total_seconds() / 3600.0,
    )
    air_is_fresh = (
        air_current["usable_as_current"]
        and air_age_hours <= MAX_AQI_AGE_HOURS
    )
    latest_available_local = latest_available.tz_convert("Asia/Karachi")

    if air_is_fresh:
        st.success(
            f"Latest station period ended: "
            f"{latest_available_local:%d %b %Y, %H:%M} PKT "
            f"({air_age_hours:.2f} hours old)"
        )

        nowcast_pm25 = air_current["last_available_nowcast_pm25_ug_m3"]
        nowcast_aqi = air_current["last_available_aqi_estimate"]
        nowcast_category = air_current["last_available_aqi_category"]

        with st.grid(3, gap="medium"):
            st.metric(
                "PM2.5 NowCast",
                f"{nowcast_pm25:.1f} µg/m³",
                border=True,
            )
            st.metric(
                "US EPA AQI estimate",
                str(nowcast_aqi),
                border=True,
            )
            st.metric(
                "AQI category",
                str(nowcast_category),
                border=True,
            )

        available_aqi = air_forecast.loc[
            (air_forecast["status"] == "available")
            & air_forecast["aqi_estimate"].notna()
        ].copy()

        if not available_aqi.empty:
            available_aqi["time_pk"] = (
                available_aqi["timestamp_utc"]
                .dt.tz_convert("Asia/Karachi")
                .dt.strftime("%d %b %H:%M")
            )

            first_aqi = int(available_aqi["aqi_estimate"].iloc[0])
            last_aqi = int(available_aqi["aqi_estimate"].iloc[-1])

            st.subheader("24-hour station AQI estimate")
            aqi_chart_data = available_aqi[["time_pk", "aqi_estimate"]].copy()

            st.echarts_chart(
                {
                    "dataset": {"source": aqi_chart_data},
                    "tooltip": {
                        "trigger": "axis",
                        "valueFormatter": "%.0f AQI",
                    },
                    "xAxis": {
                        "type": "category",
                        "axisLabel": {"hideOverlap": True},
                    },
                    "yAxis": {
                        "type": "value",
                        "name": "US EPA AQI",
                    },
                    "series": [
                        {
                            "type": "line",
                            "showSymbol": False,
                            "encode": {
                                "x": "time_pk",
                                "y": "aqi_estimate",
                            },
                        }
                    ],
                },
                height=280,
                alt=(
                    "Estimated station-level AQI changes from "
                    f"{first_aqi} to {last_aqi} over the forecast period"
                ),
            )

            aqi_table = pd.DataFrame(
                {
                    "Time (PKT)": available_aqi["time_pk"],
                    "24-hour PM2.5 mean (µg/m³)": (
                        available_aqi["pm25_24h_mean_ug_m3"].round(1)
                    ),
                    "AQI estimate": available_aqi["aqi_estimate"].round(0),
                    "AQI category": available_aqi["aqi_category"],
                }
            )

            st.dataframe(
                aqi_table,
                hide_index=True,
                alt="Hourly station-level PM2.5 AQI estimates for Karachi",
            )
        else:
            st.warning(
                "A 24-hour AQI estimate is unavailable because the rolling "
                "windows do not have 24 valid PM2.5 hours."
            )

        st.caption(
            "OpenAQ station-level PM2.5 · US EPA 2024 NowCast. "
            "The 24-hour estimate uses the configured naive last-value PM2.5 method."
        )
    else:
        last_aqi = air_current["last_available_aqi_estimate"]
        last_category = air_current["last_available_aqi_category"]

        st.warning(
            f"The latest OpenAQ period is {air_age_hours:.1f} hours old "
            f"(status: {air_current['status']}). It is shown as last available, "
            "not as current."
        )

        with st.grid(2, gap="medium"):
            st.metric(
                "Last available AQI estimate",
                str(last_aqi) if last_aqi is not None else "Unavailable",
                border=True,
            )
            st.metric(
                "Last available AQI category",
                str(last_category) if last_category else "Unavailable",
                border=True,
            )


weather_forecast_for_charts = weather_forecast.copy()
weather_forecast_for_charts["time_pk"] = (
    weather_forecast_for_charts["timestamp_utc"]
    .dt.tz_convert("Asia/Karachi")
    .dt.strftime("%d %b %H:%M")
)

st.header("Next 24 hours")

chart_specs = [
    (
        "Temperature",
        "temperature_2m_c",
        "°C",
        "Hourly Karachi temperature forecast for the next 24 hours",
    ),
    (
        "Relative humidity",
        "relative_humidity_2m_pct",
        "%",
        "Hourly Karachi relative humidity forecast for the next 24 hours",
    ),
    (
        "Wind speed",
        "wind_speed_10m_ms",
        "m/s",
        "Hourly Karachi wind speed forecast for the next 24 hours",
    ),
    (
        "Precipitation",
        "precipitation_mm",
        "mm",
        "Hourly Karachi precipitation forecast for the next 24 hours",
    ),
]

for start in range(0, len(chart_specs), 2):
    columns = st.columns(2, gap="medium")

    for column, spec in zip(columns, chart_specs[start : start + 2]):
        title, field, unit, alt_text = spec

        with column:
            with st.container(border=True):
                st.subheader(title)
                render_line_chart(
                    weather_forecast_for_charts,
                    field,
                    unit,
                    alt_text,
                )


weather_forecast_table = pd.DataFrame(
    {
        "Time (PKT)": weather_forecast_for_charts["time_pk"],
        "Temperature (°C)": weather_forecast["temperature_2m_c"].round(1),
        "Humidity (%)": weather_forecast["relative_humidity_2m_pct"].round(0),
        "Precipitation (mm)": weather_forecast["precipitation_mm"].round(2),
        "Wind speed (m/s)": weather_forecast["wind_speed_10m_ms"].round(1),
        "Wind direction (°)": weather_forecast["wind_direction_10m_deg"].round(0),
        "Surface pressure (hPa)": weather_forecast["surface_pressure_hpa"].round(1),
    }
)

with st.container(border=True):
    st.subheader("Hourly weather forecast table")
    st.dataframe(
        weather_forecast_table,
        hide_index=True,
        alt="Open-Meteo hourly weather forecast for Karachi for the next 24 hours",
    )


st.caption(
    "Weather source: Open-Meteo, CC BY 4.0. "
    "Air quality source: OpenAQ Karachi station 4838122, sensor 13407059. "
    "AQI values are station-level estimates, not citywide measurements. "
    "Pressure is displayed in hPa and kept separate from the NASA POWER model feature."
)

st.divider()
st.header("Ask AgentWeather")
st.caption(
    "Ask about current Karachi weather, the next 24 hours, or the station-level AQI."
)

if "agentweather_messages" not in st.session_state:
    st.session_state.agentweather_messages = []

messages = st.session_state.agentweather_messages

for message in messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

        if message.get("provider_status"):
            st.caption(
                f"Response mode: {message['provider_status']}"
                + (
                    f" · Model: {message['model']}"
                    if message.get("model")
                    else ""
                )
            )

prompt = st.chat_input(
    "Ask about current weather or the next 24 hours in Karachi"
)

if prompt:
    recent_messages = messages[-6:]
    recent_context = "\n".join(
        f"{message['role']}: {message['content']}"
        for message in recent_messages
    )

    if recent_context:
        contextual_question = (
            f"Recent conversation:\n{recent_context}\n\n"
            f"Current user question:\n{prompt}"
        )
    else:
        contextual_question = prompt

    messages.append({"role": "user", "content": prompt})

    with st.chat_message("user"):
        st.markdown(prompt)

    answer = (
        "The agent workflow could not complete. "
        "The dashboard data above is still available."
    )
    provider_status = "unavailable"
    model_name = None

    with st.chat_message("assistant"):
        try:
            with st.status(
                "Running the weather and air-quality agents",
                expanded=False,
            ) as workflow_status:
                result = run_weather_agents(
                    question=contextual_question,
                    weather_current=weather_current,
                    weather_forecast=weather_forecast,
                    air_current=air_current or {},
                    air_forecast=(
                        air_forecast if air_forecast is not None else []
                    ),
                )

                workflow_status.update(
                    label="Coordinator combined the agent findings",
                    state="complete",
                )

            answer = result["answer"]
            provider_status = result["provider_status"]
            model_name = result["model"]

            st.markdown(answer)
            st.caption(
                f"Response mode: {provider_status}"
                + (f" · Model: {model_name}" if model_name else "")
            )

        except Exception as exc:
            st.error(answer)
            print(f"Agent workflow error: {type(exc).__name__}: {exc}")

    messages.append(
        {
            "role": "assistant",
            "content": answer,
            "provider_status": provider_status,
            "model": model_name,
        }
    )