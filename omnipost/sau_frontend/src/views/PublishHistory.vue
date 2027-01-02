<template>
  <div class="publish-history" :class="{ 'is-mobile': isMobile }">
    <div class="page-header">
      <div class="header-left">
        <h1>{{ activeLine === 'personal' ? '个人 IP' : '通用宣发' }}</h1>
        <p class="subtitle">
          {{ activeLine === 'personal' ? '小红书 / 微信公众号 / X · 选题库、草稿排期与发布总览' : '河狸云全产品一稿五投 · 平台总览、草稿排期与已发记录' }}
          <span v-if="lastUpdated" class="last-updated">· {{ lastUpdated }} 自动刷新</span>
        </p>
      </div>

      <div class="header-right-nav">
        <el-radio-group v-model="activeTab" :size="isMobile ? 'small' : 'default'" @change="handleTabChange">
          <el-radio-button label="overview">
            <el-icon v-if="!isMobile"><DataBoard /></el-icon> {{ isMobile ? '总览' : '平台总览' }}
          </el-radio-button>
          <el-radio-button v-if="activeLine === 'personal'" label="report">
            <el-icon v-if="!isMobile"><TrendCharts /></el-icon> {{ isMobile ? '报告' : '运营报告' }}
          </el-radio-button>
          <el-radio-button v-if="activeLine === 'personal'" label="topics">
            <el-icon v-if="!isMobile"><Collection /></el-icon> {{ isMobile ? `选题(${topicBoard.summary.todo})` : `选题库 (${topicBoard.summary.total})` }}
          </el-radio-button>
          <el-radio-button label="drafts">
            <el-icon v-if="!isMobile"><FolderOpened /></el-icon> {{ isMobile ? `草稿(${draftList.length})` : `草稿与排期 (${draftList.length})` }}
          </el-radio-button>
          <el-radio-button label="history">
            <el-icon v-if="!isMobile"><List /></el-icon> {{ isMobile ? `已发(${total})` : `已发布 (${total})` }}
          </el-radio-button>
        </el-radio-group>
        <el-button :icon="Refresh" :size="isMobile ? 'small' : 'default'" circle :loading="refreshingAll" title="立即刷新台账" @click="refreshAll(true)" />
      </div>
    </div>

    <!-- 1. 平台总览视图（由独立菜单锁定当前内容线） -->
    <template v-if="activeTab === 'overview'">
      <el-card v-loading="loadingOverview" class="table-card overview-card">
        <template #header>
          <div class="section-header">
            <span class="section-title">
              {{ activeLine === 'personal' ? '个人 IP（小红书 / 公众号 / X）' : '通用宣发（河狸云全产品）' }}
            </span>
            <el-tag v-if="!isMobile && activeLine === 'general'" type="info" size="small">飞书台账为对账备份，完结走 publish_episode.py --record-published</el-tag>
            <el-tag v-else-if="!isMobile" type="success" size="small">选题去重看 PERSONAL_IP_TOPICS.md；平台草稿与排期以本页为准</el-tag>
          </div>
        </template>
        <div v-if="isMobile" class="mobile-card-list">
          <div v-for="row in overviewRows" :key="row.platform_type" class="m-card">
            <div class="m-card-top">
              <el-tag :type="getPlatformTagType(row.platform_type)" effect="plain">{{ row.platform_name }}</el-tag>
              <div class="m-stats">
                <span>已发 <strong>{{ row.published_count }}</strong></span>
                <span v-if="row.under_review_count" class="num-review">审 {{ row.under_review_count }}</span>
                <span>草稿 <strong>{{ row.draft_count }}</strong></span>
              </div>
            </div>
            <div v-if="row.latest_published" class="m-card-body">
              <div class="m-label">最近发布</div>
              <a v-if="row.latest_published.published_url" :href="row.latest_published.published_url" target="_blank" class="m-title">{{ row.latest_published.title || '（无标题）' }}</a>
              <div v-else class="m-title-plain">{{ row.latest_published.title || '（无标题）' }}</div>
              <div class="meta-time">{{ row.latest_published.published_at }}</div>
            </div>
            <div v-if="row.next_plan" class="m-card-body">
              <div class="m-label">下一篇计划</div>
              <div :class="['plan-time', { 'is-overdue': row.next_plan.overdue }]">
                {{ row.next_plan.planned_at }}
                <el-tag v-if="row.next_plan.status === 'scheduled'" size="small" type="success" style="margin-left: 4px">已预排期</el-tag>
                <el-tag v-if="row.next_plan.overdue" size="small" type="danger" style="margin-left: 4px">已过期</el-tag>
              </div>
              <div class="meta-sub">{{ row.next_plan.title }}</div>
            </div>
            <div class="m-card-actions">
              <el-button size="small" plain type="primary" @click="jumpToHistory(activeLine, row.platform_type)">看已发</el-button>
              <el-button size="small" plain @click="jumpToDrafts(activeLine, row.platform_type)">看草稿</el-button>
            </div>
          </div>
        </div>
        <el-table v-else :data="overviewRows" stripe style="width: 100%" empty-text="暂无平台数据">
          <el-table-column label="平台" width="120">
            <template #default="{ row }">
              <el-tag :type="getPlatformTagType(row.platform_type)" effect="plain">{{ row.platform_name }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="已发 / 审核中" width="130" align="center">
            <template #default="{ row }">
              <strong class="num-primary">{{ row.published_count }}</strong>
              <span v-if="row.under_review_count" class="num-review"> / {{ row.under_review_count }} 审</span>
            </template>
          </el-table-column>
          <el-table-column label="最近一篇" min-width="260" show-overflow-tooltip>
            <template #default="{ row }">
              <template v-if="row.latest_published">
                <el-tag v-if="row.latest_published.status === 'under_review'" size="small" type="warning" style="margin-right: 6px">审核中</el-tag>
                <a
                  v-if="row.latest_published.published_url"
                  :href="row.latest_published.published_url"
                  target="_blank"
                  class="title-text"
                >{{ row.latest_published.title || '（无标题）' }}</a>
                <span v-else>{{ row.latest_published.title || '（无标题）' }}</span>
                <div class="meta-time">{{ row.latest_published.published_at }}</div>
              </template>
              <span v-else class="text-muted">暂无发布记录</span>
            </template>
          </el-table-column>
          <el-table-column label="当前草稿" width="110" align="center">
            <template #default="{ row }">
              <el-button v-if="row.draft_count" link type="primary" @click="jumpToDrafts(activeLine, row.platform_type)">
                {{ row.draft_count }} 篇
              </el-button>
              <span v-else class="text-muted">0</span>
            </template>
          </el-table-column>
          <el-table-column label="下一篇计划" min-width="220" show-overflow-tooltip>
            <template #default="{ row }">
              <template v-if="row.next_plan">
                <span :class="['plan-time', { 'is-overdue': row.next_plan.overdue }]">
                  {{ row.next_plan.planned_at }}
                  <el-tag v-if="row.next_plan.status === 'scheduled'" size="small" type="success" style="margin-left: 4px">已预排期</el-tag>
                  <el-tag v-if="row.next_plan.overdue" size="small" type="danger" style="margin-left: 4px">已过期</el-tag>
                </span>
                <div class="meta-sub">{{ row.next_plan.title }}</div>
              </template>
              <span v-else class="text-muted">未排期</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="140" align="center">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="jumpToHistory(activeLine, row.platform_type)">看已发</el-button>
              <el-button link type="primary" size="small" @click="jumpToDrafts(activeLine, row.platform_type)">看草稿</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </template>

    <!-- 1.5 个人 IP 三端运营报告与第一性原理诊断视图 -->
    <template v-else-if="activeTab === 'report' && activeLine === 'personal'">
      <PersonalIpReport
        :report="ipReport"
        :loading="loadingReport"
        :syncing="syncingReport"
        :is-mobile="isMobile"
        @sync="handleSyncIpReport"
        @jump-drafts="activeTab = 'drafts'"
      />
    </template>

    <!-- 2. 已发布记录视图 -->
    <template v-else-if="activeTab === 'history'">
      <el-card class="filter-card">
        <div class="toolbar">
          <div class="left-filters">
            <el-select v-model="filterPlatform" placeholder="全部平台" clearable style="width: 130px" @change="loadHistory">
              <el-option label="全部平台" :value="null" />
              <el-option v-for="(name, type) in platformMap" :key="type" :label="name" :value="Number(type)" />
            </el-select>

            <el-select v-model="filterStatus" placeholder="全部状态" clearable style="width: 130px" @change="loadHistory">
              <el-option label="全部状态" value="" />
              <el-option label="已发布" value="published" />
              <el-option label="审核中" value="under_review" />
              <el-option label="已存草稿" value="draft" />
              <el-option label="发布中" value="publishing" />
              <el-option label="发布失败" value="failed" />
              <el-option label="仅预览" value="preview" />
            </el-select>

            <el-input
              v-model="searchKeyword"
              placeholder="搜索标题或内容..."
              clearable
              style="width: 240px"
              @keyup.enter="loadHistory"
              @clear="loadHistory"
            >
              <template #prefix>
                <el-icon><Search /></el-icon>
              </template>
            </el-input>

            <el-button type="primary" @click="loadHistory">查询</el-button>
            <el-button @click="resetFilters">重置</el-button>
          </div>
        </div>
      </el-card>

      <el-card class="table-card">
        <div v-if="isMobile" v-loading="loading" class="mobile-card-list">
          <div v-if="!historyList.length" class="m-empty">暂无发布记录</div>
          <div v-for="row in historyList" :key="row.id" class="m-card">
            <div class="m-card-top">
              <div class="m-tags">
                <el-tag :type="getPlatformTagType(row.platform_type)" effect="plain" size="small">
                  {{ row.platform_name || platformMap[row.platform_type] || ('平台' + row.platform_type) }}
                </el-tag>
                <el-tag v-if="row.form_label" size="small" type="info" effect="plain">
                  {{ row.form_label }}
                </el-tag>
              </div>
              <el-tag size="small" :type="getStatusTag(row.status)">{{ getStatusLabel(row.status) }}</el-tag>
            </div>
            <div class="m-title" @click="showDetail(row)">{{ row.title || '（无标题）' }}</div>
            <div class="meta-time">{{ row.published_at || row.created_at }}</div>
            <div class="m-card-actions">
              <el-link v-if="row.published_url" :href="row.published_url" target="_blank" type="primary">打开链接</el-link>
              <el-button size="small" link type="primary" @click="showDetail(row)">详情</el-button>
              <el-popconfirm title="确定要删除这条发布记录吗？" @confirm="handleDelete(row.id)">
                <template #reference>
                  <el-button size="small" link type="danger">删除</el-button>
                </template>
              </el-popconfirm>
            </div>
          </div>
        </div>
        <el-table v-else v-loading="loading" :data="historyList" stripe style="width: 100%" empty-text="暂无发布记录">
          <el-table-column prop="id" label="ID" width="65" align="center" />

          <el-table-column label="平台" width="120" align="center">
            <template #default="{ row }">
              <el-tag :type="getPlatformTagType(row.platform_type)" effect="plain">
                {{ row.platform_name || platformMap[row.platform_type] || ('平台' + row.platform_type) }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column label="类型" width="90" align="center">
            <template #default="{ row }">
              <el-tag size="small" type="info" effect="plain">
                {{ row.form_label || '文章' }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column prop="title" label="标题" min-width="280" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="title-text" @click="showDetail(row)">{{ row.title || '（无标题）' }}</span>
            </template>
          </el-table-column>

          <el-table-column label="状态" width="110" align="center">
            <template #default="{ row }">
              <el-tag :type="getStatusTag(row.status)">
                {{ getStatusLabel(row.status) }}
              </el-tag>
              <el-tooltip v-if="row.error_msg" :content="row.error_msg" placement="top">
                <el-icon class="error-tip-icon"><Warning /></el-icon>
              </el-tooltip>
            </template>
          </el-table-column>

          <el-table-column label="发布链接" width="90" align="center">
            <template #default="{ row }">
              <el-link v-if="row.published_url" :href="row.published_url" target="_blank" type="primary">打开</el-link>
              <span v-else class="text-muted">—</span>
            </template>
          </el-table-column>

          <el-table-column label="发布/提交时间" width="170" align="center">
            <template #default="{ row }">
              {{ row.published_at || row.created_at }}
            </template>
          </el-table-column>

          <el-table-column label="操作" width="220" align="center" fixed="right">
            <template #default="{ row }">
              <div class="row-actions">
                <el-button
                  v-if="row.status === 'failed' && canRetryPlatform(row.platform_type)"
                  link
                  type="warning"
                  size="small"
                  :icon="RefreshRight"
                  :loading="retryingId === row.id"
                  @click="handleRetry(row)"
                >重试</el-button>
                <el-button
                  v-if="row.status === 'failed' && canRetryPlatform(row.platform_type)"
                  link
                  type="primary"
                  size="small"
                  :icon="Edit"
                  @click="loadIntoPublishCenter(row)"
                >编辑重发</el-button>
                <el-button link type="primary" size="small" @click="showDetail(row)">详情</el-button>
                <el-popconfirm title="确定要删除这条发布记录吗？" @confirm="handleDelete(row.id)">
                  <template #reference>
                    <el-button link type="danger" size="small">删除</el-button>
                  </template>
                </el-popconfirm>
              </div>
            </template>
          </el-table-column>
        </el-table>

        <div class="pagination-wrapper">
          <el-pagination
            v-model:current-page="currentPage"
            v-model:page-size="pageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="total"
            :small="isMobile"
            :layout="isMobile ? 'total, prev, pager, next' : 'total, sizes, prev, pager, next, jumper'"
            @size-change="loadHistory"
            @current-change="loadHistory"
          />
        </div>
      </el-card>
    </template>

    <!-- 2. 个人 IP 选题库只读看板 -->
    <template v-else-if="activeTab === 'topics' && activeLine === 'personal'">
      <el-card v-loading="loadingTopics" class="table-card">
        <div class="drafts-toolbar topic-toolbar">
          <div class="draft-tip-text">
            <span>
              真源：<code>PERSONAL_IP_TOPICS.md</code> ·
              待写 <strong>{{ topicBoard.summary.todo }}</strong> /
              制作中 <strong>{{ topicBoard.summary.in_progress }}</strong> /
              已分发 <strong>{{ topicBoard.summary.published }}</strong>
              <span v-if="topicBoard.summary.archived"> / 归档 {{ topicBoard.summary.archived }}</span>
            </span>
          </div>
          <div class="draft-toolbar-actions">
            <el-select v-model="topicStatusFilter" placeholder="全部状态" style="width: 115px">
              <el-option label="全部状态" value="all" />
              <el-option label="待写" value="todo" />
              <el-option label="制作中" value="in_progress" />
              <el-option label="已分发" value="published" />
              <el-option label="归档/暂缓" value="archived" />
            </el-select>
            <el-input
              v-model="topicKeyword"
              placeholder="搜标题/概述/用法"
              clearable
              style="width: 180px"
              :prefix-icon="Search"
            />
            <el-button :icon="Refresh" circle :loading="loadingTopics" title="刷新选题库" @click="loadTopics(true)" />
          </div>
        </div>

        <el-alert
          v-if="topicBoard.summary.unlinked_drafts_count > 0"
          type="warning"
          :closable="false"
          show-icon
          style="margin-bottom: 12px"
          :title="`发现 ${topicBoard.summary.unlinked_drafts_count} 条个人 IP 草稿/排期尚未登记到 TOPICS.md：${topicBoard.unlinked_drafts.map((d) => d.title || d.draft_key).join('；')}`"
        />

        <div v-if="isMobile" class="mobile-card-list">
          <div v-if="!filteredTopics.length" class="m-empty">没有符合条件的选题</div>
          <div v-for="row in filteredTopics" :key="row.row_index" class="m-card">
            <div class="m-card-top">
              <div class="m-tags">
                <el-tag size="small" :type="getTopicStatusTag(row.status_code)">{{ row.status_label }}</el-tag>
                <el-tag v-if="row.pillar" size="small" effect="plain" type="info">{{ row.pillar }}</el-tag>
              </div>
              <span class="meta-time">{{ row.date }}</span>
            </div>
            <div class="m-title-plain">{{ row.title }}</div>
            <div v-if="row.judgment" class="topic-judgment">{{ row.judgment }}</div>
            <div v-if="row.usage" class="topic-usage"><strong>怎么用：</strong>{{ row.usage }}</div>
            <div v-if="row.linked_drafts.length" class="topic-linked-tags">
              <el-tag
                v-for="d in row.linked_drafts"
                :key="d.id"
                size="small"
                :type="d.status === 'published' ? 'success' : (d.status === 'scheduled' ? 'warning' : 'info')"
                effect="plain"
              >
                {{ d.platform_name }}{{ d.form_label ? '·' + d.form_label : '' }}（{{ getStatusLabel(d.status) }}）
              </el-tag>
            </div>
            <div v-if="row.topic_key && row.linked_drafts.length" class="m-card-actions">
              <el-button size="small" plain type="primary" @click="jumpToTopicDrafts(row.topic_key)">查看关联草稿</el-button>
            </div>
          </div>
        </div>

        <el-table v-else :data="filteredTopics" stripe style="width: 100%" empty-text="没有符合条件的选题">
          <el-table-column label="状态" width="90" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="getTopicStatusTag(row.status_code)">{{ row.status_label }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="选题与核心概述" min-width="320">
            <template #default="{ row }">
              <div class="topic-title-cell">{{ row.title }}</div>
              <div v-if="row.judgment" class="topic-judgment">{{ row.judgment }}</div>
            </template>
          </el-table-column>
          <el-table-column label="怎么用 / 支柱" min-width="210">
            <template #default="{ row }">
              <div v-if="row.usage" class="topic-usage-desktop">{{ row.usage }}</div>
              <el-tag v-if="row.pillar" size="small" effect="plain" type="info" style="margin-top: 4px">{{ row.pillar }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="平台进度（自动关联）" min-width="200">
            <template #default="{ row }">
              <div v-if="row.linked_drafts.length" class="topic-linked-tags">
                <el-tag
                  v-for="d in row.linked_drafts"
                  :key="d.id"
                  size="small"
                  :type="d.status === 'published' ? 'success' : (d.status === 'scheduled' ? 'warning' : 'info')"
                  effect="plain"
                  style="cursor: pointer"
                  @click="row.topic_key && jumpToTopicDrafts(row.topic_key)"
                >
                  {{ d.platform_name }}{{ d.form_label ? '·' + d.form_label : '' }}（{{ getStatusLabel(d.status) }}）
                </el-tag>
              </div>
              <span v-else class="meta-sub">{{ row.status_code === 'todo' ? '未开写' : '未关联草稿键' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="日期" prop="date" width="110" align="center" />
        </el-table>
      </el-card>
    </template>

    <!-- 3. 草稿与排期视图 -->
    <template v-else>
      <el-card class="table-card">
        <div class="drafts-toolbar">
          <div class="draft-tip-text">
            <span>当前共 <strong>{{ draftList.length }}</strong> 篇待发草稿/预排期（未排期置顶，过期标红；已发历史镜像已隐藏）。</span>
            <el-tag
              v-if="draftTopicKey"
              closable
              size="small"
              type="primary"
              style="margin-left: 8px"
              @close="clearDraftTopicFilter"
            >
              选题：{{ draftTopicKey }}
            </el-tag>
          </div>
          <div class="draft-toolbar-actions">
            <el-select v-model="draftPlatform" placeholder="全部平台" clearable style="width: 130px" @change="loadDrafts">
              <el-option label="全部平台" :value="null" />
              <el-option v-for="(name, type) in platformMap" :key="type" :label="name" :value="Number(type)" />
            </el-select>
            <el-button :icon="Refresh" circle :loading="loadingDrafts" title="刷新草稿列表" @click="loadDrafts" />
          </div>
        </div>

        <div v-if="isMobile" v-loading="loadingDrafts" class="mobile-card-list">
          <div v-if="!draftList.length" class="m-empty">当前没有待发草稿</div>
          <div v-for="row in draftList" :key="row.id" class="m-card">
            <div class="m-card-top">
              <div class="m-tags">
                <el-tag :type="getPlatformTagType(row.platform_type)" effect="plain" size="small">
                  {{ row.platform_name || platformMap[row.platform_type] || ('平台' + row.platform_type) }}
                </el-tag>
                <el-tag v-if="row.form_label" size="small" type="info" effect="plain">
                  {{ row.form_label }}
                </el-tag>
              </div>
              <el-tag size="small" :type="row.status === 'scheduled' ? 'success' : 'info'">
                {{ row.status === 'scheduled' ? '已预排期' : '草稿' }}
              </el-tag>
            </div>
            <div class="m-title" @click="showDraftDetail(row)">{{ row.title || '（未命名草稿）' }}</div>
            <div v-if="row.external_ref" class="meta-sub">{{ row.external_ref }}</div>
            <div class="m-plan-row">
              <template v-if="row.planned_at">
                <span :class="['plan-time', { 'is-overdue': isOverdue(row.planned_at) }]">{{ row.planned_at }}</span>
                <el-tag v-if="isOverdue(row.planned_at)" size="small" type="danger">已过期</el-tag>
              </template>
              <el-tag v-else size="small" type="warning" effect="plain">待排期</el-tag>
            </div>
            <div class="m-card-actions">
              <el-button size="small" plain type="primary" @click="openPlanDialog(row)">改期</el-button>
              <el-button v-if="row.content_line === 'personal'" size="small" plain type="success" @click="openCompleteDialog(row)">标记已发</el-button>
              <el-button size="small" link type="primary" @click="showDraftDetail(row)">详情</el-button>
              <el-popconfirm title="确定要删除此草稿吗？" @confirm="handleDeleteDraft(row.id)">
                <template #reference>
                  <el-button size="small" link type="danger">删除</el-button>
                </template>
              </el-popconfirm>
            </div>
          </div>
        </div>
        <el-table v-else v-loading="loadingDrafts" :data="draftList" stripe style="width: 100%" empty-text="当前没有待发草稿">
          <el-table-column prop="id" label="ID" width="65" align="center" />

          <el-table-column label="平台" width="110" align="center">
            <template #default="{ row }">
              <el-tag :type="getPlatformTagType(row.platform_type)" effect="plain">
                {{ row.platform_name || platformMap[row.platform_type] || ('平台' + row.platform_type) }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column label="类型" width="90" align="center">
            <template #default="{ row }">
              <el-tag size="small" type="info" effect="plain">
                {{ row.form_label || '文章' }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column prop="title" label="草稿标题" min-width="260" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="title-text" @click="showDraftDetail(row)">{{ row.title || '（未命名草稿）' }}</span>
              <div v-if="row.external_ref" class="meta-sub">{{ row.external_ref }}</div>
            </template>
          </el-table-column>

          <el-table-column label="状态" width="100" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="row.status === 'scheduled' ? 'success' : 'info'">
                {{ row.status === 'scheduled' ? '已预排期' : '草稿' }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column label="计划发布时间" width="185" align="center">
            <template #default="{ row }">
              <template v-if="row.planned_at">
                <span :class="['plan-time', { 'is-overdue': isOverdue(row.planned_at) }]">
                  {{ row.planned_at }}
                </span>
                <el-tag v-if="isOverdue(row.planned_at)" size="small" type="danger" style="margin-left: 4px">已过期</el-tag>
              </template>
              <el-tag v-else size="small" type="warning" effect="plain">待排期</el-tag>
            </template>
          </el-table-column>

          <el-table-column prop="updated_at" label="更新时间" width="165" align="center" />

          <el-table-column label="操作" width="230" align="center" fixed="right">
            <template #default="{ row }">
              <div class="row-actions">
                <el-button link type="primary" size="small" @click="openPlanDialog(row)">改期</el-button>
                <el-button
                  v-if="row.content_line === 'personal'"
                  link
                  type="success"
                  size="small"
                  @click="openCompleteDialog(row)"
                >标记已发</el-button>
                <el-tooltip v-else content="通用宣发请用 publish_episode.py --record-published 完结，防绕过飞书台账" placement="top">
                  <el-button link type="info" size="small" disabled>命令行完结</el-button>
                </el-tooltip>
                <el-button link type="primary" size="small" @click="showDraftDetail(row)">详情</el-button>
                <el-popconfirm title="确定要删除此草稿吗？" @confirm="handleDeleteDraft(row.id)">
                  <template #reference>
                    <el-button link type="danger" size="small">删除</el-button>
                  </template>
                </el-popconfirm>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </template>

    <!-- 改期弹窗 -->
    <el-dialog v-model="planDialogVisible" title="设置计划发布时间" :width="isMobile ? '94%' : '460px'">
      <el-form label-width="100px">
        <el-form-item label="草稿标题">
          <span>{{ editingDraft?.title }}</span>
        </el-form-item>
        <el-form-item label="排期状态">
          <el-radio-group v-model="planForm.status">
            <el-radio label="draft">草稿（本地提醒）</el-radio>
            <el-radio label="scheduled">已预排期（平台云端定时）</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="计划时间">
          <el-date-picker
            v-model="planForm.planned_at"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm"
            format="YYYY-MM-DD HH:mm"
            placeholder="选择计划发布时间（留空则待排期）"
            style="width: 100%"
            clearable
          />
        </el-form-item>
        <el-form-item label="位置/备注">
          <el-input v-model="planForm.external_ref" placeholder="如 appmsgid=100001330 / 贴图目录" clearable />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="planDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingPlan" @click="submitPlan">保存</el-button>
      </template>
    </el-dialog>

    <!-- 个人 IP 标记已发弹窗 -->
    <el-dialog v-model="completeDialogVisible" title="标记个人 IP 草稿已发布" :width="isMobile ? '94%' : '480px'">
      <el-form label-width="95px">
        <el-form-item label="草稿标题">
          <span>{{ completingDraft?.title }}</span>
        </el-form-item>
        <el-form-item label="发布状态">
          <el-radio-group v-model="completeForm.status">
            <el-radio label="published">已发布</el-radio>
            <el-radio label="under_review">审核中</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="公开链接">
          <el-input v-model="completeForm.published_url" placeholder="选填，审核中可留空" clearable />
        </el-form-item>
        <el-form-item label="发布时间">
          <el-date-picker
            v-model="completeForm.published_at"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            format="YYYY-MM-DD HH:mm:ss"
            placeholder="留空默认当前时间"
            style="width: 100%"
            clearable
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="completeDialogVisible = false">取消</el-button>
        <el-button type="success" :loading="confirmingDrafts" @click="submitComplete">确认完结</el-button>
      </template>
    </el-dialog>

    <!-- 详情抽屉 -->
    <el-drawer v-model="detailVisible" title="记录详情" :size="isMobile ? '100%' : '500px'" direction="rtl">
      <div v-if="currentDetail" class="detail-container">
        <el-descriptions :column="1" border>
          <el-descriptions-item label="ID">{{ currentDetail.id }}</el-descriptions-item>
          <el-descriptions-item label="平台">
            <el-tag :type="getPlatformTagType(currentDetail.platform_type)" size="small">
              {{ currentDetail.platform_name || platformMap[currentDetail.platform_type] }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="内容线">{{ getContentLineLabel(currentDetail.content_line) }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="getStatusTag(currentDetail.status)">
              {{ getStatusLabel(currentDetail.status) }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item v-if="currentDetail.planned_at" label="计划时间">{{ currentDetail.planned_at }}</el-descriptions-item>
          <el-descriptions-item v-if="currentDetail.external_ref" label="位置/备注">{{ currentDetail.external_ref }}</el-descriptions-item>
          <el-descriptions-item v-if="currentDetail.published_url" label="发布链接">
            <el-link :href="currentDetail.published_url" target="_blank" type="primary">{{ currentDetail.published_url }}</el-link>
          </el-descriptions-item>
          <el-descriptions-item v-if="currentDetail.error_msg" label="错误信息">
            <span class="error-text">{{ currentDetail.error_msg }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="提交/更新">{{ currentDetail.updated_at || currentDetail.created_at }}</el-descriptions-item>
          <el-descriptions-item v-if="currentDetail.published_at" label="发布时间">{{ currentDetail.published_at }}</el-descriptions-item>
        </el-descriptions>

        <div class="content-detail-section">
          <h4>标题</h4>
          <div class="detail-box title-box">{{ currentDetail.title || '（无标题）' }}</div>

          <h4 v-if="currentDetail.content">正文内容</h4>
          <div v-if="currentDetail.content" class="detail-box body-box">{{ currentDetail.content }}</div>

          <h4 v-if="currentDetail.tags && currentDetail.tags.length">话题标签</h4>
          <div v-if="currentDetail.tags && currentDetail.tags.length" class="tags-group">
            <el-tag v-for="tag in currentDetail.tags" :key="tag" size="small" class="tag-item">#{{ tag }}</el-tag>
          </div>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { Search, Refresh, Warning, RefreshRight, Edit, List, FolderOpened, DataBoard, Collection, TrendCharts } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { http } from '@/utils/request'
import PersonalIpReport from '@/components/PersonalIpReport.vue'

const props = defineProps({
  fixedLine: {
    type: String,
    default: 'personal'
  }
})

const router = useRouter()
const route = useRoute()
const retryingId = ref(null)

const activeLine = computed(() => (props.fixedLine === 'general' ? 'general' : 'personal'))
const activeTab = ref(route.query.tab && props.fixedLine !== 'general' ? String(route.query.tab) : 'overview')
const ipReport = ref(null)
const loadingReport = ref(false)
const syncingReport = ref(false)
const lastUpdated = ref('')
const refreshingAll = ref(false)
const isMobile = ref(false)
let mql = null
const updateIsMobile = (e) => {
  isMobile.value = e ? e.matches : window.innerWidth <= 768
}

const loadingOverview = ref(false)
const overview = ref({ general: [], personal: [], server_time: '' })
const overviewRows = computed(() => (
  activeLine.value === 'personal' ? (overview.value.personal || []) : (overview.value.general || [])
))

const draftList = ref([])
const draftContentLine = ref('')
const draftPlatform = ref(null)
const draftTopicKey = ref('')
const loadingDrafts = ref(false)
const confirmingDrafts = ref(false)

const loadingTopics = ref(false)
const topicStatusFilter = ref('all')
const topicKeyword = ref('')
const topicBoard = ref({
  summary: { total: 0, todo: 0, in_progress: 0, published: 0, archived: 0, unlinked_drafts_count: 0 },
  items: [],
  unlinked_drafts: []
})
const filteredTopics = computed(() => {
  const kw = (topicKeyword.value || '').trim().toLowerCase()
  const st = topicStatusFilter.value
  return (topicBoard.value.items || []).filter((item) => {
    if (st === 'archived') {
      if (!['archived', 'paused', 'merged'].includes(item.status_code)) return false
    } else if (st !== 'all' && item.status_code !== st) {
      return false
    }
    if (!kw) return true
    const hay = `${item.title} ${item.judgment} ${item.usage} ${item.pillar}`.toLowerCase()
    return hay.includes(kw)
  })
})
const getTopicStatusTag = (code) => {
  switch (code) {
    case 'todo': return 'warning'
    case 'in_progress': return 'primary'
    case 'published': return 'success'
    default: return 'info'
  }
}

const loading = ref(false)
const historyList = ref([])
const total = ref(0)
const currentPage = ref(1)
const pageSize = ref(20)
const filterPlatform = ref(null)
const filterStatus = ref('')
const filterContentLine = ref('')
const searchKeyword = ref('')

const detailVisible = ref(false)
const currentDetail = ref(null)

const planDialogVisible = ref(false)
const editingDraft = ref(null)
const savingPlan = ref(false)
const planForm = ref({ status: 'draft', planned_at: '', external_ref: '' })

const completeDialogVisible = ref(false)
const completingDraft = ref(null)
const completeForm = ref({ status: 'published', published_url: '', published_at: '' })

const platformMap = {
  1: '小红书',
  2: '视频号',
  3: '抖音',
  4: '快手',
  5: '百家号',
  6: 'B站',
  7: '今日头条',
  8: '搜狐号',
  9: '知乎',
  10: '百度贴吧',
  11: '微博',
  12: '微信公众号',
  13: '网易号',
  14: '大鱼号',
  15: '企鹅号',
  16: 'X'
}

const canRetryPlatform = (type) => Number(type) >= 1 && Number(type) <= 15

const getPlatformTagType = (type) => {
  const map = {
    1: 'danger', 2: 'success', 3: '', 4: 'warning', 5: 'primary',
    6: 'warning', 7: 'danger', 8: 'info', 9: 'primary', 10: 'warning',
    11: 'danger', 12: 'success', 13: 'danger', 14: 'warning', 15: 'primary', 16: 'info'
  }
  return map[type] || 'info'
}

const getContentLineLabel = (line) => {
  switch (line) {
    case 'personal': return '个人 IP'
    case 'yishu': return '通用·意枢'
    case 'zhishu': return '通用·知枢'
    default: return '通用宣发'
  }
}

const getContentLineTag = (line) => (line === 'personal' ? 'success' : 'info')

const getStatusTag = (status) => {
  switch (status) {
    case 'published':
    case 'success':
    case 'scheduled': return 'success'
    case 'under_review': return 'warning'
    case 'failed': return 'danger'
    case 'publishing': return 'primary'
    case 'preview': return 'warning'
    default: return 'info'
  }
}

const getStatusLabel = (status) => {
  switch (status) {
    case 'published':
    case 'success': return '已发布'
    case 'under_review': return '审核中'
    case 'scheduled': return '已预排期'
    case 'draft': return '草稿'
    case 'failed': return '发布失败'
    case 'publishing': return '发布中...'
    case 'preview': return '仅预览'
    default: return '排队中'
  }
}

const nowMinuteStr = () => {
  const d = new Date()
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

const isOverdue = (plannedAt) => {
  if (!plannedAt) return false
  return String(plannedAt).slice(0, 16) < nowMinuteStr()
}

const markUpdated = () => {
  const d = new Date()
  const p = (n) => String(n).padStart(2, '0')
  lastUpdated.value = `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

const loadOverview = async (showLoading = true) => {
  if (showLoading) loadingOverview.value = true
  try {
    const res = await http.get('/getLedgerOverview')
    if (res && res.code === 200 && res.data) {
      overview.value = res.data
    }
  } catch (err) {
    console.error('加载台账总览异常:', err)
  } finally {
    if (showLoading) loadingOverview.value = false
  }
}

const loadHistory = async (showLoading = true) => {
  if (showLoading) loading.value = true
  try {
    const params = {
      page: currentPage.value,
      pageSize: pageSize.value,
      platform: filterPlatform.value,
      status: filterStatus.value || undefined,
      contentLine: activeLine.value,
      keyword: searchKeyword.value || undefined
    }
    const res = await http.get('/getPublishHistory', params)
    if (res && res.code === 200 && res.data) {
      historyList.value = res.data.list || []
      total.value = res.data.total || 0
    }
  } catch (err) {
    console.error('加载发布记录异常:', err)
  } finally {
    if (showLoading) loading.value = false
  }
}

const loadDrafts = async (showLoading = true) => {
  if (showLoading) loadingDrafts.value = true
  try {
    const params = {
      contentLine: activeLine.value,
      platform: draftPlatform.value || undefined,
      topicKey: draftTopicKey.value || undefined,
      status: draftTopicKey.value ? 'all' : undefined
    }
    const res = await http.get('/getDrafts', params)
    if (res && res.code === 200) {
      draftList.value = res.data || []
    }
  } catch (err) {
    console.error('加载草稿列表异常:', err)
  } finally {
    if (showLoading) loadingDrafts.value = false
  }
}

const loadTopics = async (showLoading = true) => {
  if (showLoading) loadingTopics.value = true
  try {
    const res = await http.get('/getTopicBoard')
    if (res && res.code === 200 && res.data) {
      topicBoard.value = res.data
    }
  } catch (err) {
    console.error('加载选题库异常:', err)
  } finally {
    if (showLoading) loadingTopics.value = false
  }
}

const loadIpReport = async (showLoading = true) => {
  if (showLoading) loadingReport.value = true
  try {
    const res = await http.get('/getPersonalIpReport')
    if (res && res.code === 200 && res.data) {
      ipReport.value = res.data
    }
  } catch (err) {
    console.error('加载个人 IP 运营报告异常:', err)
  } finally {
    if (showLoading) loadingReport.value = false
  }
}

const handleSyncIpReport = async () => {
  syncingReport.value = true
  try {
    const res = await http.post('/syncPersonalIpReport', {}, { timeout: 160000 })
    if (res && res.code === 200) {
      if (res.data) ipReport.value = res.data
      if (res.msg && res.msg.includes('告警')) {
        ElMessage.warning(res.msg)
      } else {
        ElMessage.success(res.msg || '三端运营报告已更新')
      }
    }
  } catch (err) {
    console.error('同步个人 IP 运营报告失败:', err)
  } finally {
    syncingReport.value = false
  }
}

const refreshAll = async (showLoading = false) => {
  if (showLoading) refreshingAll.value = true
  try {
    const tasks = [loadOverview(showLoading), loadHistory(showLoading), loadDrafts(showLoading)]
    if (activeLine.value === 'personal') {
      tasks.push(loadTopics(showLoading))
      tasks.push(loadIpReport(showLoading))
    }
    await Promise.all(tasks)
    markUpdated()
  } finally {
    if (showLoading) refreshingAll.value = false
  }
}

watch(
  () => props.fixedLine,
  () => {
    filterPlatform.value = null
    draftPlatform.value = null
    draftTopicKey.value = ''
    currentPage.value = 1
    if (activeLine.value !== 'personal' && ['topics', 'report'].includes(activeTab.value)) {
      activeTab.value = 'overview'
    }
    refreshAll(true)
  }
)

watch(
  () => route.query.tab,
  (newTab) => {
    if (newTab && activeLine.value === 'personal') {
      activeTab.value = String(newTab)
    }
  }
)

const handleTabChange = () => {
  if (activeTab.value === 'overview') loadOverview(false)
  if (activeTab.value === 'report') loadIpReport(false)
  if (activeTab.value === 'topics') loadTopics(false)
  if (activeTab.value === 'history') loadHistory(false)
  if (activeTab.value === 'drafts') loadDrafts(false)
}

const jumpToTopicDrafts = (topicKey) => {
  draftPlatform.value = null
  draftTopicKey.value = topicKey
  activeTab.value = 'drafts'
  loadDrafts()
}

const clearDraftTopicFilter = () => {
  draftTopicKey.value = ''
  loadDrafts()
}

const jumpToHistory = (line, platformType) => {
  filterContentLine.value = line
  filterPlatform.value = platformType
  filterStatus.value = ''
  currentPage.value = 1
  activeTab.value = 'history'
  loadHistory()
}

const jumpToDrafts = (line, platformType) => {
  draftContentLine.value = line
  draftPlatform.value = platformType
  activeTab.value = 'drafts'
  loadDrafts()
}

const resetFilters = () => {
  filterPlatform.value = null
  filterStatus.value = ''
  filterContentLine.value = ''
  searchKeyword.value = ''
  currentPage.value = 1
  loadHistory()
}

const showDetail = (row) => {
  currentDetail.value = row
  detailVisible.value = true
}

const showDraftDetail = (row) => {
  currentDetail.value = { ...row, content: row.body || row.content, is_draft: true }
  detailVisible.value = true
}

const openPlanDialog = (row) => {
  editingDraft.value = row
  planForm.value = {
    status: row.status === 'scheduled' ? 'scheduled' : 'draft',
    planned_at: row.planned_at || '',
    external_ref: row.external_ref || ''
  }
  planDialogVisible.value = true
}

const submitPlan = async () => {
  if (!editingDraft.value) return
  savingPlan.value = true
  try {
    const res = await http.post('/updateDraftPlan', {
      id: editingDraft.value.id,
      status: planForm.value.status,
      planned_at: planForm.value.planned_at || '',
      external_ref: planForm.value.external_ref || ''
    })
    if (res && res.code === 200) {
      ElMessage.success('排期已更新')
      planDialogVisible.value = false
      await refreshAll(false)
    } else {
      ElMessage.error(res?.msg || '更新排期失败')
    }
  } catch (e) {
    ElMessage.error(e?.response?.data?.msg || '更新排期失败')
  } finally {
    savingPlan.value = false
  }
}

const openCompleteDialog = (row) => {
  completingDraft.value = row
  completeForm.value = { status: 'published', published_url: '', published_at: '' }
  completeDialogVisible.value = true
}

const submitComplete = async () => {
  if (!completingDraft.value) return
  confirmingDrafts.value = true
  try {
    const res = await http.post('/confirmDrafts', {
      id: completingDraft.value.id,
      status: completeForm.value.status,
      published_url: completeForm.value.published_url || '',
      published_at: completeForm.value.published_at || ''
    })
    if (res && res.code === 200) {
      ElMessage.success(res.msg || '已更新发布台账')
      completeDialogVisible.value = false
      await refreshAll(false)
    } else {
      ElMessage.error(res?.msg || '标记失败')
    }
  } catch (e) {
    ElMessage.error(e?.response?.data?.msg || '标记失败')
  } finally {
    confirmingDrafts.value = false
  }
}

const handleDelete = async (id) => {
  try {
    const res = await http.post('/deletePublishHistory', { id })
    if (res.code === 200) {
      ElMessage.success('删除成功')
      await refreshAll(false)
    } else {
      ElMessage.error(res.msg || '删除失败')
    }
  } catch {
    ElMessage.error('删除异常')
  }
}

const handleDeleteDraft = async (id) => {
  try {
    const res = await http.post('/deleteDraft', { id })
    if (res && res.code === 200) {
      ElMessage.success('草稿已删除')
      await refreshAll(false)
    } else {
      ElMessage.error(res?.msg || '删除草稿失败')
    }
  } catch {
    ElMessage.error('删除草稿失败')
  }
}

const handleRetry = async (row) => {
  if (!row || !row.id) return
  retryingId.value = row.id
  try {
    const res = await http.post('/retryPublish', { id: row.id })
    if (res && res.code === 200) {
      ElMessage.success('已发起重试，后台正在自动执行...')
      await refreshAll(false)
    } else {
      ElMessage.error(res?.msg || '发起重试失败')
    }
  } catch (err) {
    ElMessage.error(err?.response?.data?.msg || '发起重试失败')
  } finally {
    retryingId.value = null
  }
}

const loadIntoPublishCenter = (row) => {
  if (!row) return
  try {
    sessionStorage.setItem('retry_publish_data', JSON.stringify({
      platform_type: row.platform_type,
      content_type: row.content_type || 'article',
      title: row.title || '',
      content: row.content || '',
      tags: row.tags || [],
      files: row.files || []
    }))
    router.push('/publish-center')
  } catch {
    ElMessage.error('载入发布中心失败')
  }
}

let autoRefreshTimer = null
const canAutoPoll = () => (
  document.visibilityState === 'visible' &&
  !planDialogVisible.value &&
  !completeDialogVisible.value &&
  !detailVisible.value
)

const onVisibilityChange = () => {
  if (canAutoPoll()) refreshAll(false)
}

onMounted(() => {
  mql = window.matchMedia('(max-width: 768px)')
  updateIsMobile(mql)
  mql.addEventListener('change', updateIsMobile)
  refreshAll(true)
  autoRefreshTimer = setInterval(() => {
    if (canAutoPoll()) refreshAll(false)
  }, 15000)
  document.addEventListener('visibilitychange', onVisibilityChange)
})

onUnmounted(() => {
  if (mql) mql.removeEventListener('change', updateIsMobile)
  if (autoRefreshTimer) {
    clearInterval(autoRefreshTimer)
    autoRefreshTimer = null
  }
  document.removeEventListener('visibilitychange', onVisibilityChange)
})
</script>

<style scoped lang="scss">
.publish-history {
  padding: 20px;

  .page-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 12px;
    flex-wrap: wrap;
    gap: 12px;

    .header-left {
      h1 {
        margin: 0 0 6px 0;
        font-size: 24px;
        font-weight: 600;
        color: #303133;
      }

      .subtitle {
        margin: 0;
        font-size: 13px;
        color: #909399;
      }

      .last-updated {
        color: #67c23a;
      }
    }

    .header-right-nav {
      display: flex;
      align-items: center;
      gap: 10px;
    }
  }

  .line-tabs {
    margin-bottom: 12px;

    :deep(.el-tabs__header) {
      margin-bottom: 0;
    }

    :deep(.el-tabs__item) {
      font-size: 15px;
      font-weight: 600;
    }
  }

  .overview-card {
    .section-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }

    .section-title {
      font-weight: 600;
      font-size: 15px;
      color: #303133;
    }
  }

  .num-primary {
    font-size: 16px;
    color: #303133;
  }

  .num-review {
    font-size: 12px;
    color: #e6a23c;
  }

  .meta-time, .meta-sub {
    font-size: 12px;
    color: #909399;
    margin-top: 2px;
  }

  .plan-time {
    font-weight: 500;
    color: #409EFF;

    &.is-overdue {
      color: #F56C6C;
      font-weight: 600;
    }
  }

  .drafts-toolbar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 16px;
    padding-bottom: 12px;
    border-bottom: 1px dashed #ebeef5;
    gap: 12px;
    flex-wrap: wrap;

    .draft-tip-text {
      font-size: 13px;
      color: #606266;
      strong {
        color: #e6a23c;
        font-size: 15px;
      }
    }

    .draft-toolbar-actions {
      display: flex;
      align-items: center;
      gap: 10px;
    }
  }

  .filter-card {
    margin-bottom: 16px;

    .toolbar {
      display: flex;
      justify-content: space-between;
      align-items: center;

      .left-filters {
        display: flex;
        gap: 10px;
        align-items: center;
        flex-wrap: wrap;
      }
    }
  }

  .table-card {
    .title-text {
      color: #409EFF;
      cursor: pointer;
      font-weight: 500;
      text-decoration: none;
      &:hover {
        text-decoration: underline;
      }
    }

    .error-tip-icon {
      color: #F56C6C;
      margin-left: 4px;
      vertical-align: middle;
    }

    .row-actions {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      white-space: nowrap;
    }

    .pagination-wrapper {
      margin-top: 20px;
      display: flex;
      justify-content: flex-end;
    }
  }

  .text-muted {
    color: #c0c4cc;
  }

  .detail-container {
    .content-detail-section {
      margin-top: 20px;
      h4 {
        margin: 14px 0 6px 0;
        font-size: 15px;
        color: #303133;
      }
      .detail-box {
        background: #F8F9FA;
        border-radius: 6px;
        padding: 12px;
        border: 1px solid #E4E7ED;
        font-size: 14px;
        line-height: 1.6;
        color: #303133;
        white-space: pre-wrap;
        word-break: break-all;
      }
      .title-box { font-weight: 600; }
      .tags-group { display: flex; gap: 8px; flex-wrap: wrap; }
    }
    .error-text { color: #F56C6C; font-size: 13px; }
  }

  // 手机端卡片样式
  .mobile-card-list {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .m-empty {
    text-align: center;
    color: #909399;
    padding: 24px 0;
    font-size: 13px;
  }

  .m-card {
    border: 1px solid #ebeef5;
    border-radius: 8px;
    padding: 12px;
    background: #fff;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .m-card-top {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }

  .m-tags {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .m-stats {
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 12px;
    color: #606266;
    strong { color: #303133; font-size: 14px; }
  }

  .m-card-body {
    border-top: 1px dashed #f0f2f5;
    padding-top: 8px;
  }

  .m-label {
    font-size: 11px;
    color: #909399;
    margin-bottom: 2px;
  }

  .m-title {
    color: #409EFF;
    font-size: 14px;
    font-weight: 500;
    line-height: 1.45;
    text-decoration: none;
    word-break: break-word;
  }

  .m-title-plain {
    color: #303133;
    font-size: 14px;
    font-weight: 500;
    line-height: 1.45;
    word-break: break-word;
  }

  .m-plan-row {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
  }

  .m-card-actions {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 10px;
    border-top: 1px solid #f5f7fa;
    padding-top: 8px;
    flex-wrap: wrap;
  }

  .topic-title-cell {
    font-weight: 600;
    color: #303133;
    line-height: 1.4;
  }

  .topic-judgment {
    margin-top: 4px;
    font-size: 12px;
    color: #606266;
    line-height: 1.5;
  }

  .topic-usage {
    margin-top: 6px;
    font-size: 12px;
    color: #409eff;
    line-height: 1.4;
  }

  .topic-usage-desktop {
    font-size: 12px;
    color: #303133;
    line-height: 1.5;
  }

  .topic-linked-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    margin-top: 6px;
  }

  &.is-mobile {
    padding: 4px 0 16px;

    .page-header {
      margin-bottom: 12px;

      .header-left h1 { font-size: 20px; }
      .header-right-nav {
        width: 100%;
        justify-content: space-between;
      }
    }

    :deep(.el-card__header) { padding: 12px; }
    :deep(.el-card__body) { padding: 10px; }

    .filter-card .toolbar .left-filters {
      width: 100%;
      .el-select, .el-input { width: 100% !important; }
    }

    .draft-toolbar-actions {
      width: 100%;
      .el-select { flex: 1; width: auto !important; }
    }

    .pagination-wrapper {
      justify-content: center;
      margin-top: 12px;
    }
  }
}
</style>
