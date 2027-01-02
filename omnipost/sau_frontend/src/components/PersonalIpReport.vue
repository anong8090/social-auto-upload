<template>
  <div class="ip-report" :class="{ 'is-mobile': isMobile }" v-loading="loading && !report">
    <!-- 顶部同步状态与定期自动更新栏 -->
    <el-card class="status-banner-card" shadow="never">
      <div class="banner-row">
        <div class="banner-left">
          <div class="banner-title-line">
            <span class="banner-title">三端运营报告 · 第一性原理诊断</span>
            <el-tag
              size="small"
              :type="report?.meta?.launchd_loaded ? 'success' : 'warning'"
              effect="plain"
            >
              {{
                report?.meta?.launchd_loaded
                  ? `定时自动更新已开启（每日 ${(report.meta.schedule_times || []).join(' / ')}）`
                  : `定时计划：每日 ${(report?.meta?.schedule_times || []).join(' / ')}`
              }}
            </el-tag>
          </div>
          <div class="banner-meta">
            <template v-if="report?.meta?.last_run">
              最近采集：<strong>{{ report.meta.last_run.finished_at || report.meta.last_run.started_at }}</strong>
              · 触发源：<code>{{ triggerLabel(report.meta.last_run.trigger_source) }}</code>
              · 状态：<strong>{{ report.meta.last_run.status }}</strong>
              · 更新条目：<strong>{{ report.meta.last_run.items_upserted }}</strong>
            </template>
            <template v-else>
              尚未执行首次创作者后台采集，可点击右侧按钮立即拉取三端最新数据
            </template>
          </div>
        </div>
        <div class="banner-actions">
          <el-button
            type="primary"
            :icon="Refresh"
            :loading="syncing"
            :size="isMobile ? 'small' : 'default'"
            @click="$emit('sync')"
          >
            {{ syncing ? '正在通过 Ego 只读采集中...' : '立即采集并更新报告' }}
          </el-button>
        </div>
      </div>

      <el-alert
        v-if="report?.meta?.has_errors"
        type="warning"
        show-icon
        :closable="false"
        style="margin-top: 12px"
        title="最近一次同步存在采集告警（未静默覆盖旧快照，请核查对应平台登录态）"
      >
        <template #default>
          <ul class="err-list">
            <li v-for="(err, idx) in report.meta.active_errors" :key="idx">{{ err }}</li>
          </ul>
        </template>
      </el-alert>
    </el-card>

    <template v-if="report">
      <!-- 1. 三平台核心漏斗对比卡片 -->
      <div class="kpi-grid">
        <el-card
          v-for="plat in report.platforms"
          :key="plat.platform_type"
          class="kpi-card"
          shadow="never"
        >
          <div class="kpi-top">
            <span class="kpi-plat-name">{{ plat.platform_name }}</span>
            <el-tag size="small" :type="plat.badge_type" effect="dark">{{ plat.badge_text }}</el-tag>
          </div>

          <div class="kpi-main-num">
            <span class="followers-num">{{ plat.followers != null ? `${plat.followers} 粉` : '待采集' }}</span>
            <span
              v-if="plat.followers_delta != null && plat.followers_delta !== 0"
              :class="['delta-chip', plat.followers_delta > 0 ? 'is-up' : 'is-down']"
            >
              {{ plat.followers_delta > 0 ? `+${plat.followers_delta}` : plat.followers_delta }}
            </span>
            <span class="sub-follower">{{ plat.sub_follower_label }}</span>
          </div>

          <div class="primary-metric-box">
            <span class="pm-label">{{ plat.primary_metric_label }}</span>
            <strong class="pm-val">{{ plat.primary_metric_value }}</strong>
          </div>

          <div class="sec-metrics-grid">
            <div v-for="m in plat.secondary_metrics" :key="m.label" class="sec-item">
              <div class="sec-label">{{ m.label }}</div>
              <div class="sec-val">{{ m.value }}</div>
            </div>
          </div>

          <div class="cadence-line">{{ plat.cadence_status }}</div>
          <div class="bottleneck-box">
            <strong>卡点：</strong>{{ plat.bottleneck }}
          </div>
        </el-card>
      </div>

      <!-- 2. 数据趋势图表 -->
      <div class="charts-grid">
        <el-card class="chart-card" shadow="never">
          <div class="card-head">
            <div class="card-title">X 近 14 日展示构成（对外回复 vs 原创）</div>
            <div class="card-sub">验证第一流量入口：大 V 热帖真话回复停摆即断流，原生长文撑起主页货架</div>
          </div>
          <div class="chart-legend">
            <span><i class="dot dot-blue" />对外回复展示</span>
            <span><i class="dot dot-teal" />原创（长文/串推/短帖）</span>
          </div>
          <svg viewBox="0 0 420 185" width="100%" height="185" class="svg-chart">
            <line x1="36" y1="152" x2="412" y2="152" stroke="#DCDFE6" stroke-width="1" />
            <line x1="36" y1="100" x2="412" y2="100" stroke="#EBEEF5" stroke-width="1" stroke-dasharray="3,3" />
            <line x1="36" y1="48" x2="412" y2="48" stroke="#EBEEF5" stroke-width="1" stroke-dasharray="3,3" />
            <text x="32" y="155" text-anchor="end" font-size="9" fill="#909399">0</text>
            <text x="32" y="103" text-anchor="end" font-size="9" fill="#909399">{{ xAxisMidLabel }}</text>
            <text x="32" y="51" text-anchor="end" font-size="9" fill="#909399">{{ xAxisMaxLabel }}</text>
            <g v-for="(bar, idx) in xDailyBars" :key="bar.date">
              <rect :x="bar.x" :y="bar.origY" :width="bar.w" :height="bar.origH" rx="2" fill="#13C2C2" />
              <rect :x="bar.x" :y="bar.replyY" :width="bar.w" :height="bar.replyH" rx="2" fill="#409EFF" />
              <text
                v-if="bar.total > 0"
                :x="bar.x + bar.w / 2"
                :y="Math.max(12, bar.topY - 4)"
                text-anchor="middle"
                font-size="8"
                :fill="bar.total >= 1500 ? '#409EFF' : '#606266'"
                :font-weight="bar.total >= 1500 ? '700' : '400'"
              >{{ formatCompact(bar.total) }}</text>
              <text
                v-if="idx % 2 === 0 || idx === xDailyBars.length - 1"
                :x="bar.x + bar.w / 2"
                y="168"
                text-anchor="middle"
                font-size="8.5"
                fill="#909399"
              >{{ bar.label }}</text>
            </g>
          </svg>
        </el-card>

        <el-card class="chart-card" shadow="never">
          <div class="card-head">
            <div class="card-title">小红书近期笔记曝光轨迹与连发挤压预警</div>
            <div class="card-sub">红色代表间隔 &lt;{{ report.meta?.targets?.xhs_min_interval_hours || 48 }}h 连发或低曝挤压样本</div>
          </div>
          <div class="chart-legend">
            <span><i class="dot dot-green" />控频正常分发</span>
            <span><i class="dot dot-red" />连发挤压 / 低曝</span>
          </div>
          <svg viewBox="0 0 420 185" width="100%" height="185" class="svg-chart">
            <line x1="36" y1="152" x2="412" y2="152" stroke="#DCDFE6" stroke-width="1" />
            <line x1="36" :y1="xhsColdLineY" x2="412" :y2="xhsColdLineY" stroke="#E6A23C" stroke-width="1" stroke-dasharray="4,3" />
            <text x="410" :y="xhsColdLineY - 4" text-anchor="end" font-size="8.5" fill="#E6A23C">
              冷启动线 {{ report.charts.xhs_cold_start_line }}曝
            </text>
            <g v-for="bar in xhsNoteBars" :key="bar.item_id">
              <rect :x="bar.x" :y="bar.y" :width="bar.w" :height="bar.h" rx="2.5" :fill="bar.squeezed ? '#F56C6C' : '#67C23A'" />
              <text :x="bar.x + bar.w / 2" :y="Math.max(13, bar.y - 4)" text-anchor="middle" font-size="8.5" :fill="bar.squeezed ? '#F56C6C' : '#303133'" font-weight="600">{{ bar.impressions }}</text>
              <text :x="bar.x + bar.w / 2" y="168" text-anchor="middle" font-size="8" fill="#909399">{{ bar.date_label }}</text>
            </g>
          </svg>
        </el-card>
      </div>

      <!-- 3. 三端内容切口与形态实测效率横评 -->
      <el-card class="eff-card" shadow="never">
        <div class="card-head">
          <div class="card-title">三端内容形态与选题切口实测效率横评（实时数据库归一化）</div>
          <div class="card-sub">条宽与指标全部随 SQLite 最新快照动态计算</div>
        </div>
        <div class="eff-bars">
          <div v-for="row in report.charts.efficiency_bars" :key="row.label" class="eff-row">
            <span class="eff-label">{{ row.label }}</span>
            <div class="eff-track">
              <div :class="['eff-fill', `tone-${row.tone}`]" :style="{ width: `${Math.max(4, Math.min(100, row.score))}%` }" />
            </div>
            <span class="eff-val">{{ row.metric_text }}</span>
          </div>
        </div>
      </el-card>

      <!-- 4. 第一性原理 × 大 V 标杆四大诊断 -->
      <div class="section-block-title">第一性原理 × 头部大 V 标杆诊断</div>
      <div class="diag-grid">
        <el-card v-for="d in report.diagnoses" :key="d.id" :class="['diag-card', `sev-${d.severity}`]" shadow="never">
          <div class="diag-top">
            <span class="diag-dim">{{ d.dimension }}</span>
            <el-tag size="small" :type="d.severity === 'danger' ? 'danger' : (d.severity === 'warning' ? 'warning' : 'success')">
              {{ d.severity === 'danger' ? '头号瓶颈' : (d.severity === 'warning' ? '重点校准' : '验证有效') }}
            </el-tag>
          </div>
          <h3 class="diag-title">{{ d.title }}</h3>
          <div class="diag-line"><strong>实测证据：</strong>{{ d.evidence }}</div>
          <div class="diag-line"><strong>第一性原理：</strong>{{ d.first_principle }}</div>
          <div class="diag-line"><strong>大 V 经验：</strong>{{ d.benchmark }}</div>
          <div class="diag-action"><strong>下一步动作：</strong>{{ d.action }}</div>
        </el-card>
      </div>

      <!-- 5. 本周执行处方 & 待发排期联动 -->
      <el-card class="action-card" shadow="never">
        <template #header>
          <div class="action-head">
            <span class="card-title">本周『文热图硬 · 减量提质』执行清单</span>
            <el-button v-if="report.pending_drafts?.length" size="small" type="primary" plain @click="$emit('jump-drafts')">
              管理 {{ report.pending_drafts.length }} 篇待发草稿/排期
            </el-button>
          </div>
        </template>
        <div class="action-list">
          <div v-for="act in report.action_plan" :key="act.step" class="action-item">
            <div class="act-title-row">
              <strong>{{ act.step }}</strong>
              <el-tag size="small" effect="plain" type="primary">{{ act.tag }}</el-tag>
            </div>
            <div class="act-detail">{{ act.detail }}</div>
          </div>
        </div>
      </el-card>

      <!-- 6. 三端作品漏斗明细表 -->
      <IpReportItemsTable :items-by-platform="report.items_by_platform" />
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Refresh } from '@element-plus/icons-vue'
import IpReportItemsTable from '@/components/stats/IpReportItemsTable.vue'

const props = defineProps({
  report: { type: Object, default: null },
  loading: { type: Boolean, default: false },
  syncing: { type: Boolean, default: false },
  isMobile: { type: Boolean, default: false }
})

defineEmits(['sync', 'jump-drafts'])

function triggerLabel(src) {
  if (src === 'launchd') return '定时自动 (LaunchAgent)'
  if (src === 'manual') return '网页手动触发'
  return src || '命令行'
}

function formatCompact(n) {
  if (n == null) return ''
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`
  return String(n)
}

const xCapMax = computed(() => {
  const rows = props.report?.charts?.x_daily || []
  if (!rows.length) return 2000
  const sorted = rows.map((r) => r.total_impressions || 0).sort((a, b) => b - a)
  const second = sorted[1] || sorted[0] || 1000
  return Math.max(1200, Math.min(sorted[0] || 2000, Math.round(second * 1.6)))
})

const xAxisMaxLabel = computed(() => `${formatCompact(xCapMax.value)}+`)
const xAxisMidLabel = computed(() => formatCompact(Math.round(xCapMax.value / 2)))

const xDailyBars = computed(() => {
  const rows = props.report?.charts?.x_daily || []
  if (!rows.length) return []
  const cap = xCapMax.value || 2000
  const chartH = 118
  const baseY = 152
  const slotW = 370 / rows.length
  const barW = Math.max(10, Math.min(18, slotW - 7))
  return rows.map((r, idx) => {
    const total = r.total_impressions || 0
    const scaledTotalH = total > 0 ? Math.max(3, Math.min(chartH, (total / cap) * chartH)) : 0
    const origRatio = total > 0 ? (r.original_impressions || 0) / total : 0
    const origH = Math.round(scaledTotalH * origRatio)
    const replyH = Math.max(0, Math.round(scaledTotalH) - origH)
    const origY = baseY - origH
    const replyY = origY - replyH
    return {
      date: r.date,
      label: r.label,
      total,
      x: Math.round(42 + idx * slotW),
      w: Math.round(barW),
      origY,
      origH,
      replyY,
      replyH,
      topY: replyH > 0 ? replyY : origY
    }
  })
})

const xhsMaxImp = computed(() => {
  const rows = props.report?.charts?.xhs_recent || []
  return Math.max(400, ...rows.map((r) => r.impressions || 0))
})

const xhsColdLineY = computed(() => {
  const line = props.report?.charts?.xhs_cold_start_line || 250
  return Math.round(152 - Math.min(115, (line / xhsMaxImp.value) * 115))
})

const xhsNoteBars = computed(() => {
  const rows = props.report?.charts?.xhs_recent || []
  if (!rows.length) return []
  const slotW = 370 / rows.length
  const barW = Math.max(12, Math.min(22, slotW - 10))
  return rows.map((r, idx) => {
    const h = Math.max(4, Math.round(((r.impressions || 0) / xhsMaxImp.value) * 115))
    return { ...r, x: Math.round(44 + idx * slotW), w: Math.round(barW), h, y: 152 - h }
  })
})
</script>

<style scoped lang="scss">
.ip-report {
  display: flex;
  flex-direction: column;
  gap: 14px;
  .status-banner-card {
    border-radius: 8px;
    .banner-row { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
    .banner-title-line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 4px; }
    .banner-title { font-size: 16px; font-weight: 700; color: #303133; }
    .banner-meta { font-size: 12.5px; color: #606266; }
    .err-list { margin: 4px 0 0 16px; padding: 0; font-size: 12px; }
  }
  .kpi-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; }
  .charts-grid, .diag-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
  &.is-mobile { .kpi-grid, .charts-grid, .diag-grid, .action-list { grid-template-columns: 1fr; } }
  .kpi-card {
    border-radius: 8px;
    .kpi-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
    .kpi-plat-name { font-size: 14px; font-weight: 700; color: #303133; }
    .kpi-main-num { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
    .followers-num { font-size: 24px; font-weight: 800; color: #303133; }
    .delta-chip {
      font-size: 12px; font-weight: 700; padding: 1px 6px; border-radius: 10px;
      &.is-up { background: #f0f9eb; color: #67c23a; }
      &.is-down { background: #fef0f0; color: #f56c6c; }
    }
    .sub-follower { font-size: 12px; color: #909399; }
    .primary-metric-box {
      display: flex; justify-content: space-between; align-items: center; background: #f5f7fa;
      padding: 7px 10px; border-radius: 6px; font-size: 12.5px; margin-bottom: 10px;
      .pm-label { color: #606266; }
      .pm-val { color: #303133; font-size: 13.5px; }
    }
    .sec-metrics-grid {
      display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; margin-bottom: 10px;
      .sec-item { background: #fafafa; border: 1px solid #ebeef5; border-radius: 6px; padding: 6px 8px; }
      .sec-label { font-size: 11px; color: #909399; margin-bottom: 2px; }
      .sec-val { font-size: 12.5px; font-weight: 700; color: #303133; }
    }
    .cadence-line { font-size: 12px; color: #409eff; margin-bottom: 8px; font-weight: 500; }
    .bottleneck-box { border-top: 1px dashed #ebeef5; padding-top: 8px; font-size: 12px; line-height: 1.55; color: #606266; }
  }
  .card-head { margin-bottom: 8px; }
  .card-title { font-size: 14.5px; font-weight: 700; color: #303133; }
  .card-sub { font-size: 12px; color: #909399; margin-top: 2px; }
  .chart-legend {
    display: flex; gap: 14px; font-size: 12px; color: #606266; margin-bottom: 6px;
    .dot { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 5px; vertical-align: middle; }
    .dot-blue { background: #409eff; } .dot-teal { background: #13c2c2; } .dot-green { background: #67c23a; } .dot-red { background: #f56c6c; }
  }
  .eff-bars { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
  .eff-row { display: grid; grid-template-columns: 215px 1fr 155px; align-items: center; gap: 10px; font-size: 12.5px; }
  &.is-mobile .eff-row { grid-template-columns: 140px 1fr 112px; font-size: 11.5px; }
  .eff-track { height: 14px; background: #ebeef5; border-radius: 4px; overflow: hidden; }
  .eff-fill {
    height: 100%; border-radius: 4px;
    &.tone-success { background: #67c23a; } &.tone-primary { background: #409eff; }
    &.tone-warning { background: #e6a23c; } &.tone-danger { background: #f56c6c; }
  }
  .eff-val { text-align: right; font-weight: 600; color: #303133; white-space: nowrap; }
  .section-block-title { font-size: 15px; font-weight: 700; color: #303133; margin-top: 4px; }
  .diag-card {
    border-radius: 8px; border-left: 4px solid #409eff;
    &.sev-danger { border-left-color: #f56c6c; } &.sev-warning { border-left-color: #e6a23c; } &.sev-success { border-left-color: #67c23a; }
    .diag-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
    .diag-dim { font-size: 12px; font-weight: 600; color: #909399; }
    .diag-title { font-size: 14.5px; font-weight: 700; color: #303133; margin: 0 0 8px 0; line-height: 1.4; }
    .diag-line { font-size: 12.5px; color: #606266; line-height: 1.55; margin-bottom: 6px; }
    .diag-action { margin-top: 8px; padding: 8px 10px; background: #f4f4f5; border-radius: 6px; font-size: 12.5px; color: #303133; line-height: 1.55; }
  }
  .action-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
  .action-list { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  .action-item {
    border: 1px solid #ebeef5; border-radius: 6px; padding: 10px 12px; background: #fafafa;
    .act-title-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; font-size: 13px; color: #303133; }
    .act-detail { font-size: 12.5px; color: #606266; line-height: 1.55; }
  }
}
</style>
