<script setup lang="ts">
withDefaults(defineProps<{ name: string; size?: number }>(), { size: 20 })
</script>

<template>
  <svg
    class="app-icon"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
    focusable="false"
  >
    <template v-if="name === 'logo'">
      <path
        fill="currentColor"
        d="M12 1.7 21.3 7.5c1 .6 1.5 1.5 1.5 2.6v8.4c0 1.9-1.3 3.2-3.2 3.2H4.4c-1.9 0-3.2-1.3-3.2-3.2v-8.4c0-1.1.5-2 1.5-2.6L12 1.7Z"
      />
      <path fill="#fff" d="M6.9 14.6c0-1.2 1-2.2 2.2-2.2h2.1V17H9.1a2.2 2.2 0 0 1-2.2-2.4Z" />
      <path fill="#fff" d="M11.6 11.7c4.1.9 6.8 2.6 8.2 4.8.4.6-.1 1.4-.8 1.4h-7.4v-6.2Z" />
    </template>

    <template v-else-if="name === 'plus'">
      <circle cx="12" cy="12" r="9.2" stroke="currentColor" stroke-width="1.9" />
      <path d="M12 7.4v9.2M7.4 12h9.2" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" />
    </template>

    <template v-else-if="name === 'cursor'">
      <path
        d="M5.6 3.4 18.6 10.9l-6.1 1.8-2.6 5.9L5.6 3.4Z"
        stroke="currentColor"
        stroke-width="1.8"
        stroke-linejoin="round"
      />
    </template>

    <template v-else-if="name === 'hand'">
      <path
        d="M9.6 12.4V6.3a1.55 1.55 0 0 1 3.1 0v4.2m0-4.5a1.5 1.5 0 0 1 3 0v4.9m0-3.6a1.45 1.45 0 0 1 2.9 0V15c0 3.2-2.2 5.4-5.4 5.4h-1.3c-2.2 0-3.9-1.2-4.9-3.1l-1.9-3.6a1.45 1.45 0 0 1 2.4-1.5l1.3 1.6"
        stroke="currentColor"
        stroke-width="1.5"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </template>

    <template v-else-if="name === 'heart-filled'">
      <path
        fill="currentColor"
        d="M12 20.6c-.3 0-.6-.1-.8-.3C7.4 17.1 3 13.7 3 8.9 3 6 5.2 3.8 8 3.8c1.6 0 3.1.8 4 2.1.9-1.3 2.4-2.1 4-2.1 2.8 0 5 2.2 5 5.1 0 4.8-4.4 8.2-8.2 11.4-.2.2-.5.3-.8.3Z"
      />
    </template>

    <template v-else-if="name === 'heart'">
      <path
        d="M12 20.2c-.2 0-.4-.1-.6-.3C7.7 16.9 3.5 13.6 3.5 8.9 3.5 6.2 5.6 4.1 8.2 4.1c1.6 0 3 .8 3.8 2.1.8-1.3 2.2-2.1 3.8-2.1 2.6 0 4.7 2.1 4.7 4.8 0 4.7-4.2 8-7.9 11-.2.2-.4.3-.6.3Z"
        stroke="currentColor"
        stroke-width="1.8"
        stroke-linejoin="round"
      />
    </template>

    <template v-else-if="name === 'cloud'">
      <path
        fill="currentColor"
        d="M7.1 19.5h9.4a4 4 0 0 0 .6-7.96A6 6 0 0 0 5.4 12.6 3.5 3.5 0 0 0 7.1 19.5Z"
      />
      <path
        d="m9 14.7 1.9 1.9 3.6-3.7"
        stroke="#fff"
        stroke-width="1.9"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </template>

    <template v-else-if="name === 'close'">
      <path d="M5 5l14 14M19 5 5 19" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" />
    </template>

    <template v-else-if="name === 'eye'">
      <path
        d="M2.6 12S6.1 5.8 12 5.8 21.4 12 21.4 12 17.9 18.2 12 18.2 2.6 12 2.6 12Z"
        stroke="currentColor"
        stroke-width="1.7"
        stroke-linejoin="round"
      />
      <circle cx="12" cy="12" r="3" stroke="currentColor" stroke-width="1.7" />
    </template>

    <template v-else-if="name === 'eye-off'">
      <path
        d="M2.6 12S6.1 5.8 12 5.8c1.6 0 3 .5 4.3 1.2M21.4 12s-3.5 6.2-9.4 6.2c-1.6 0-3-.5-4.3-1.2"
        stroke="currentColor"
        stroke-width="1.7"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
      <path d="M4.5 4.5l15 15" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" />
    </template>

    <template v-else-if="name === 'person'">
      <path
        fill="currentColor"
        d="M12 12.2a3.8 3.8 0 1 0 0-7.6 3.8 3.8 0 0 0 0 7.6Zm-6.8 7.2c.5-3.7 3.3-6 6.8-6s6.3 2.3 6.8 6Z"
      />
    </template>

    <template v-else-if="name === 'login'">
      <path
        d="M13 4.2h4.6c.9 0 1.6.7 1.6 1.6v12.4c0 .9-.7 1.6-1.6 1.6H13M4 12h11m0 0-3.7-3.7M15 12l-3.7 3.7"
        stroke="currentColor"
        stroke-width="1.8"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </template>

    <template v-else-if="name === 'check'">
      <path
        d="M5 12.6l4.2 4.2L19 7"
        stroke="currentColor"
        stroke-width="2.4"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </template>

    <template v-else-if="name === 'toast-error'">
      <circle cx="12" cy="12" r="10" fill="currentColor" />
      <path d="M8.5 8.5l7 7m0-7-7 7" stroke="#fff" stroke-width="1.9" stroke-linecap="round" />
    </template>

    <template v-else-if="name === 'toast-success'">
      <circle cx="12" cy="12" r="10" fill="currentColor" />
      <path
        d="M7.6 12.3l3 3 5.8-6"
        stroke="#fff"
        stroke-width="1.9"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </template>

    <template v-else-if="name === 'toast-info'">
      <circle cx="12" cy="12" r="10" fill="currentColor" />
      <path d="M12 10.8v5.4" stroke="#fff" stroke-width="1.9" stroke-linecap="round" />
      <circle cx="12" cy="7.6" r="1.2" fill="#fff" />
    </template>

    <template v-else-if="name === 'shield'">
      <path
        d="M12 3.2 19 6v5.6c0 4.2-2.7 7.3-7 9.2-4.3-1.9-7-5-7-9.2V6l7-2.8Z"
        stroke="currentColor"
        stroke-width="1.6"
        stroke-linejoin="round"
      />
      <path
        d="m9 11.8 2.2 2.2 3.8-4"
        stroke="currentColor"
        stroke-width="1.6"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </template>

    <template v-else-if="name === 'bold'">
      <text
        x="12"
        y="17.4"
        text-anchor="middle"
        font-size="15.5"
        font-weight="800"
        font-family="Arial, 'PingFang SC', sans-serif"
        fill="currentColor"
      >
        B
      </text>
    </template>

    <template v-else-if="name === 'italic'">
      <text
        x="12"
        y="17.2"
        text-anchor="middle"
        font-size="15"
        font-weight="700"
        font-style="italic"
        font-family="Georgia, 'Times New Roman', serif"
        fill="currentColor"
      >
        I
      </text>
    </template>

    <template v-else-if="name === 'underline'">
      <text
        x="12"
        y="14.8"
        text-anchor="middle"
        font-size="14"
        font-weight="600"
        font-family="Arial, 'PingFang SC', sans-serif"
        fill="currentColor"
      >
        U
      </text>
      <path d="M6.8 19h10.4" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" />
    </template>

    <template v-else-if="name === 'strike'">
      <text
        x="12"
        y="17.2"
        text-anchor="middle"
        font-size="14.5"
        font-weight="700"
        font-family="Arial, 'PingFang SC', sans-serif"
        fill="currentColor"
      >
        S
      </text>
      <path d="M5.8 12h12.4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
    </template>

    <template v-else-if="name === 'list-ul'">
      <circle cx="5.2" cy="7" r="1.4" fill="currentColor" />
      <circle cx="5.2" cy="12" r="1.4" fill="currentColor" />
      <circle cx="5.2" cy="17" r="1.4" fill="currentColor" />
      <path
        d="M9.6 7h9.4M9.6 12h9.4M9.6 17h9.4"
        stroke="currentColor"
        stroke-width="1.7"
        stroke-linecap="round"
      />
    </template>

    <template v-else-if="name === 'list-ol'">
      <path
        d="M9.6 7h9.4M9.6 12h9.4M9.6 17h9.4"
        stroke="currentColor"
        stroke-width="1.7"
        stroke-linecap="round"
      />
      <text x="3.1" y="9.1" font-size="7" font-weight="700" font-family="Arial, sans-serif" fill="currentColor">
        1
      </text>
      <text x="3.1" y="14.1" font-size="7" font-weight="700" font-family="Arial, sans-serif" fill="currentColor">
        2
      </text>
      <text x="3.1" y="19.1" font-size="7" font-weight="700" font-family="Arial, sans-serif" fill="currentColor">
        3
      </text>
    </template>

    <template v-else-if="name === 'restore'">
      <path
        d="M4.5 9.2A7.6 7.6 0 1 1 4.6 15"
        stroke="currentColor"
        stroke-width="1.9"
        stroke-linecap="round"
      />
      <path
        d="M4.3 4.4v4.9h4.9"
        stroke="currentColor"
        stroke-width="1.9"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </template>

    <template v-else-if="name === 'sparkle'">
      <path
        fill="currentColor"
        d="M12 2.4l2.2 6.2 6.2 2.1-6.2 2.1L12 21.6l-2.2-8.8L3.6 10.7l6.2-2.1L12 2.4Z"
      />
    </template>
  </svg>
</template>
