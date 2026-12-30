/** 有几件事等你做。菜单上的数字和页面用同一份，对得上 */
import { defineStore } from 'pinia'

export const useTodoStore = defineStore('todoStore', () => {
  /** 等你决定的订单 */
  const orders = ref(0)
  return { orders }
})
