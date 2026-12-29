<template>
  <section class="templates">
    <h1>Screen templates</h1>
    <p>
      Choose a starting point, then select the project where you want to add the
      screen.
    </p>
    <div class="patterns">
      <button
        v-for="item in SCREEN_TEMPLATES"
        :key="item.id"
        class="pattern"
        :aria-pressed="selected === item.id"
        @click="selected = item.id"
      >
        <FeatherIcon :name="item.icon" class="w-5 h-5" />
        <strong>{{ item.label }}</strong>
        <span>{{ item.description }}</span>
      </button>
    </div>
    <h2>Choose a project</h2>
    <p v-if="projects.loading">Loading projects…</p>
    <p v-else-if="projects.error">
      Could not load projects. Reload this page to try again.
    </p>
    <p v-else-if="!projects.data?.length">
      Create a project to use this template.
    </p>
    <router-link
      v-for="project in projects.data"
      :key="project.name"
      class="project"
      :to="{
        name: 'ProjectScreens',
        params: { projectId: project.name },
        query: { template: selected },
      }"
    >
      {{ project.project_title || project.name }}
      <FeatherIcon name="arrow-right" class="w-4 h-4" />
    </router-link>
    <button class="project" @click="showNew = true">
      New project <FeatherIcon name="plus" class="w-4 h-4" />
    </button>
    <NewProjectDialog v-model="showNew" />
  </section>
</template>

<script setup>
import { ref } from 'vue'
import { useRoute } from 'vue-router'
import { FeatherIcon } from 'frappe-ui'
import { projects } from '@/data/projects'
import NewProjectDialog from '@/components/NewProjectDialog.vue'
import { SCREEN_TEMPLATES } from './builder/composables/screenTemplates'

const requested = useRoute().query.template
const selected = ref(
  SCREEN_TEMPLATES.find((item) => item.id === requested)?.id || 'essentials'
)
const showNew = ref(false)
</script>

<style scoped>
.templates {
  max-width: 840px;
  padding: 24px;
  margin: 0 auto;
  color: var(--text);
}
h1 {
  font-size: 22px;
  font-weight: 650;
}
h2 {
  font-weight: 600;
  margin: 24px 0 8px;
}
p,
.pattern span {
  font-size: 14px;
  color: var(--text-muted);
}
.patterns {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 12px;
  margin-top: 20px;
}
.pattern,
.project {
  display: flex;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  text-align: left;
}
.pattern {
  flex-direction: column;
  gap: 8px;
}
.pattern[aria-pressed='true'],
.pattern:hover,
.project:hover {
  border-color: var(--brand);
}
.pattern[aria-pressed='true'] {
  box-shadow: 0 0 0 1px var(--brand);
}
.project {
  align-items: center;
  justify-content: space-between;
  width: 100%;
  margin-top: 8px;
}
</style>
