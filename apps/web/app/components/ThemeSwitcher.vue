<script setup lang="ts">
import { Check, Monitor, Moon, Sun } from "lucide-vue-next";
import { preferences, type Preference } from "~~/shared/theme";
const icons = { light: Sun, dark: Moon, system: Monitor };
const { preference, select } = useTheme();
const open = ref(false);
const holder = ref<HTMLElement>();
const trigger = ref<HTMLButtonElement>();
const menu = ref<HTMLElement>();

function focusChoice(index: number) {
  const buttons = menu.value?.querySelectorAll("button");
  if (buttons) buttons[(index + buttons.length) % buttons.length]?.focus();
}
async function show() {
  open.value = true;
  await nextTick();
  focusChoice(preferences.indexOf(preference.value));
}
function dismiss(choice?: Preference) {
  if (choice) select(choice);
  open.value = false;
  trigger.value?.focus();
}
function outside(event: Event) {
  if (
    open.value &&
    event.target instanceof Node &&
    !holder.value?.contains(event.target)
  )
    open.value = false;
}
onMounted(() => {
  document.addEventListener("pointerdown", outside);
  document.addEventListener("focusin", outside);
});
onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", outside);
  document.removeEventListener("focusin", outside);
});
</script>
<template>
  <div class="theme-switch" ref="holder" @keydown.esc.stop.prevent="dismiss()">
    <button
      ref="trigger"
      class="theme-trigger"
      aria-haspopup="menu"
      :aria-expanded="open"
      :aria-label="'Theme, ' + preference"
      :title="'Change theme (' + preference + ')'"
      @click="open ? dismiss() : show()"
      @keydown.down.prevent="show"
      @keydown.up.prevent="show"
    >
      <component
        v-for="mode in preferences"
        :key="mode"
        :is="icons[mode]"
        :class="mode"
        :size="18"
        aria-hidden="true"
      />
    </button>
    <div
      v-if="open"
      ref="menu"
      class="theme-options"
      role="menu"
      aria-label="Theme"
      @keydown.home.prevent="focusChoice(0)"
      @keydown.end.prevent="focusChoice(-1)"
    >
      <button
        v-for="(mode, index) in preferences"
        :key="mode"
        role="menuitemradio"
        :aria-checked="preference === mode"
        tabindex="-1"
        @keydown.down.prevent="focusChoice(index + 1)"
        @keydown.up.prevent="focusChoice(index - 1)"
        @click="dismiss(mode)"
      >
        <component :is="icons[mode]" :size="17" aria-hidden="true" />
        {{ mode[0]!.toUpperCase() + mode.slice(1) }}
        <Check v-if="preference === mode" :size="16" aria-hidden="true" />
      </button>
    </div>
  </div>
</template>
<style scoped>
.theme-switch {
  position: relative;
  flex: none;
}
.theme-trigger {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border: 1px solid var(--line);
  color: var(--secondary);
  border-radius: 50%;
}
.theme-trigger svg {
  display: none;
}
:global(html[data-preference="light"] .theme-trigger .light),
:global(html[data-preference="dark"] .theme-trigger .dark),
:global(
  html:not([data-preference="light"], [data-preference="dark"])
    .theme-trigger
    .system
) {
  display: block;
}
.theme-trigger:hover,
.theme-options button:hover {
  background: var(--hover);
}
.theme-trigger[aria-expanded="true"],
.theme-options [aria-checked="true"] {
  background: var(--selected);
  color: var(--link);
}
.theme-options {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: 50;
  width: 166px;
  padding: 6px;
  border-radius: 10px;
  background: var(--dropdown);
  border: 1px solid var(--line);
  box-shadow: var(--shadow);
}
.theme-options button {
  display: grid;
  grid-template-columns: 18px 1fr 16px;
  gap: 10px;
  align-items: center;
  width: 100%;
  text-align: left;
  padding: 0 10px;
  min-height: 44px;
  border-radius: 6px;
  font-size: 14px;
  font-weight: 600;
}
.theme-options button:focus-visible {
  outline-offset: -2px;
}
@media (max-width: 900px) {
  .theme-trigger {
    width: 44px;
    height: 44px;
    border: none;
  }
}
</style>
