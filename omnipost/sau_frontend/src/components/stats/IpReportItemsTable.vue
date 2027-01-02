<template>
  <el-card class="items-card" shadow="never">
    <template #header>
      <div class="items-head">
        <span class="card-title">各平台作品真实漏斗明细</span>
        <el-radio-group v-model="detailPlatform" size="small">
          <el-radio-button label="1">小红书 ({{ (itemsByPlatform?.['1'] || []).length }})</el-radio-button>
          <el-radio-button label="12">公众号 ({{ (itemsByPlatform?.['12'] || []).length }})</el-radio-button>
          <el-radio-button label="16">X ({{ (itemsByPlatform?.['16'] || []).length }})</el-radio-button>
        </el-radio-group>
      </div>
    </template>

    <!-- 小红书明细 -->
    <el-table
      v-if="detailPlatform === '1'"
      :data="itemsByPlatform?.['1'] || []"
      stripe
      size="small"
      style="width: 100%"
    >
      <el-table-column prop="title" label="笔记标题" min-width="210" show-overflow-tooltip />
      <el-table-column label="漏斗分型" width="165">
        <template #default="{ row }">
          <el-tag size="small" :type="row.funnel_level" effect="plain">{{ row.funnel_tag }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="曝光" width="80" align="right">
        <template #default="{ row }">{{ row.impressions ?? '—' }}</template>
      </el-table-column>
      <el-table-column label="观看" width="75" align="right">
        <template #default="{ row }">{{ row.read_count ?? '—' }}</template>
      </el-table-column>
      <el-table-column label="封面CTR" width="88" align="right">
        <template #default="{ row }">{{ row.ctr_pct != null ? `${row.ctr_pct}%` : '—' }}</template>
      </el-table-column>
      <el-table-column label="平均停留" width="88" align="right">
        <template #default="{ row }">{{ row.avg_duration_sec != null ? `${row.avg_duration_sec}s` : '—' }}</template>
      </el-table-column>
      <el-table-column label="藏 / 赞 / 评" width="110" align="center">
        <template #default="{ row }">
          <strong>{{ row.collect_count ?? 0 }}</strong> / {{ row.like_count ?? 0 }} / {{ row.comment_count ?? 0 }}
        </template>
      </el-table-column>
      <el-table-column label="涨粉" width="65" align="center">
        <template #default="{ row }">{{ row.follow_gain ?? '—' }}</template>
      </el-table-column>
      <el-table-column prop="published_at" label="发布时间" width="152" />
    </el-table>

    <!-- 公众号明细 -->
    <el-table
      v-else-if="detailPlatform === '12'"
      :data="itemsByPlatform?.['12'] || []"
      stripe
      size="small"
      style="width: 100%"
    >
      <el-table-column label="文章/贴图标题" min-width="230" show-overflow-tooltip>
        <template #default="{ row }">
          <a v-if="row.published_url" :href="row.published_url" target="_blank" class="item-link">{{ row.title }}</a>
          <span v-else>{{ row.title }}</span>
        </template>
      </el-table-column>
      <el-table-column label="漏斗分型" width="165">
        <template #default="{ row }">
          <el-tag size="small" :type="row.funnel_level" effect="plain">{{ row.funnel_tag }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="read_count" label="阅读" width="75" align="right" />
      <el-table-column prop="share_count" label="分享" width="70" align="right" />
      <el-table-column label="分享率" width="82" align="right">
        <template #default="{ row }">{{ row.share_rate_pct }}%</template>
      </el-table-column>
      <el-table-column label="赞 / 在看 / 评" width="115" align="center">
        <template #default="{ row }">
          {{ row.like_count ?? 0 }} / {{ row.zaikan ?? 0 }} / {{ row.comment_count ?? 0 }}
        </template>
      </el-table-column>
      <el-table-column label="总互动率" width="88" align="right">
        <template #default="{ row }">
          <strong :style="{ color: row.engage_rate_pct >= 30 ? '#67C23A' : 'inherit' }">{{ row.engage_rate_pct }}%</strong>
        </template>
      </el-table-column>
      <el-table-column prop="published_at" label="发表时间" width="152" />
    </el-table>

    <!-- X 明细 -->
    <el-table
      v-else
      :data="itemsByPlatform?.['16'] || []"
      stripe
      size="small"
      style="width: 100%"
    >
      <el-table-column label="帖子内容 / 标题" min-width="230" show-overflow-tooltip>
        <template #default="{ row }">
          <a v-if="row.published_url" :href="row.published_url" target="_blank" class="item-link">{{ row.title }}</a>
          <span v-else>{{ row.title }}</span>
        </template>
      </el-table-column>
      <el-table-column label="类型" width="125">
        <template #default="{ row }">
          <el-tag size="small" :type="row.funnel_level" effect="plain">{{ row.funnel_tag }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="展示量" width="88" align="right">
        <template #default="{ row }">{{ row.read_count ?? '—' }}</template>
      </el-table-column>
      <el-table-column label="书签 / 赞 / 评" width="115" align="center">
        <template #default="{ row }">
          <strong>{{ row.collect_count ?? 0 }}</strong> / {{ row.like_count ?? 0 }} / {{ row.comment_count ?? 0 }}
        </template>
      </el-table-column>
      <el-table-column label="主页访问" width="82" align="right">
        <template #default="{ row }">{{ row.profile_visits ?? '—' }}</template>
      </el-table-column>
      <el-table-column label="新关注" width="72" align="right">
        <template #default="{ row }">{{ row.new_follows ?? '—' }}</template>
      </el-table-column>
      <el-table-column prop="published_at" label="日期" width="152" />
    </el-table>
  </el-card>
</template>

<script setup>
import { ref } from 'vue'

defineProps({
  itemsByPlatform: {
    type: Object,
    default: () => ({})
  }
})

const detailPlatform = ref('1')
</script>

<style scoped lang="scss">
.items-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.card-title {
  font-size: 14.5px;
  font-weight: 700;
  color: #303133;
}
.item-link {
  color: #409eff;
  text-decoration: none;
  &:hover { text-decoration: underline; }
}
</style>
