import { ElMessage } from 'element-plus'
import { h } from 'vue'

/** 能改回的操作做完后用它：说清做了什么，旁边放“撤销”。8 秒后消失。label 可以换成别的，例如“看进度” */
export const doneWithUndo = (text: string, undo: () => void, label = '撤销') => {
  const message = ElMessage({
    type: 'success',
    duration: 8000,
    showClose: true,
    message: h('span', { class: 'el-message__content' }, [
      text,
      h(
        'button',
        {
          type: 'button',
          class: 'undo',
          onClick: () => {
            message.close()
            undo()
          }
        },
        label
      )
    ])
  })
}
