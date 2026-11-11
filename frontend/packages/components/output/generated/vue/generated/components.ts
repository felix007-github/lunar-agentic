/* eslint-disable */
/* tslint:disable */
/* auto-generated vue proxies */
import { defineContainer, type StencilVueComponent } from '@stencil/vue-output-target/runtime';

import type { JSX } from '@lpcp/components/dist/components';

import { defineCustomElement as defineWtAvatar } from '@lpcp/components/dist/components/wt-avatar.js';
import { defineCustomElement as defineWtAvatarGroup } from '@lpcp/components/dist/components/wt-avatar-group.js';
import { defineCustomElement as defineWtBadge } from '@lpcp/components/dist/components/wt-badge.js';
import { defineCustomElement as defineWtButton } from '@lpcp/components/dist/components/wt-button.js';
import { defineCustomElement as defineWtCheckbox } from '@lpcp/components/dist/components/wt-checkbox.js';
import { defineCustomElement as defineWtDivider } from '@lpcp/components/dist/components/wt-divider.js';
import { defineCustomElement as defineWtGridLayout } from '@lpcp/components/dist/components/wt-grid-layout.js';
import { defineCustomElement as defineWtHeatBar } from '@lpcp/components/dist/components/wt-heat-bar.js';
import { defineCustomElement as defineWtIcon } from '@lpcp/components/dist/components/wt-icon.js';
import { defineCustomElement as defineWtInput } from '@lpcp/components/dist/components/wt-input.js';
import { defineCustomElement as defineWtLink } from '@lpcp/components/dist/components/wt-link.js';
import { defineCustomElement as defineWtLoading } from '@lpcp/components/dist/components/wt-loading.js';
import { defineCustomElement as defineWtLogo } from '@lpcp/components/dist/components/wt-logo.js';
import { defineCustomElement as defineWtModal } from '@lpcp/components/dist/components/wt-modal.js';
import { defineCustomElement as defineWtNotification } from '@lpcp/components/dist/components/wt-notification.js';
import { defineCustomElement as defineWtProgress } from '@lpcp/components/dist/components/wt-progress.js';
import { defineCustomElement as defineWtRadio } from '@lpcp/components/dist/components/wt-radio.js';
import { defineCustomElement as defineWtScrollbar } from '@lpcp/components/dist/components/wt-scrollbar.js';
import { defineCustomElement as defineWtSearch } from '@lpcp/components/dist/components/wt-search.js';
import { defineCustomElement as defineWtSwitch } from '@lpcp/components/dist/components/wt-switch.js';
import { defineCustomElement as defineWtTabBar } from '@lpcp/components/dist/components/wt-tab-bar.js';
import { defineCustomElement as defineWtTag } from '@lpcp/components/dist/components/wt-tag.js';
import { defineCustomElement as defineWtTooltip } from '@lpcp/components/dist/components/wt-tooltip.js';
import { defineCustomElement as defineWtTree } from '@lpcp/components/dist/components/wt-tree.js';



export const WtAvatar: StencilVueComponent<JSX.WtAvatar> = /*@__PURE__*/ defineContainer<JSX.WtAvatar>('wt-avatar', defineWtAvatar, [
  'src',
  'alt',
  'text',
  'size',
  'shape',
  'styles'
]);


export const WtAvatarGroup: StencilVueComponent<JSX.WtAvatarGroup> = /*@__PURE__*/ defineContainer<JSX.WtAvatarGroup>('wt-avatar-group', defineWtAvatarGroup, [
  'max',
  'size',
  'list',
  'shape'
]);


export const WtBadge: StencilVueComponent<JSX.WtBadge> = /*@__PURE__*/ defineContainer<JSX.WtBadge>('wt-badge', defineWtBadge, [
  'value',
  'max',
  'isDot',
  'hidden',
  'type'
]);


export const WtButton: StencilVueComponent<JSX.WtButton> = /*@__PURE__*/ defineContainer<JSX.WtButton>('wt-button', defineWtButton, [
  'type',
  'size',
  'disabled',
  'loading',
  'plain',
  'click-btn'
], [
  'click-btn'
]);


export const WtCheckbox: StencilVueComponent<JSX.WtCheckbox, JSX.WtCheckbox["modelValue"]> = /*@__PURE__*/ defineContainer<JSX.WtCheckbox, JSX.WtCheckbox["modelValue"]>('wt-checkbox', defineWtCheckbox, [
  'label',
  'checked',
  'modelValue',
  'trueValue',
  'falseValue',
  'disabled',
  'indeterminate',
  'size',
  'name',
  'required',
  'wt-change',
  'updateModelValue'
], [
  'wt-change',
  'updateModelValue'
],
'modelValue', 'updateModelValue', 'detail');


export const WtDivider: StencilVueComponent<JSX.WtDivider> = /*@__PURE__*/ defineContainer<JSX.WtDivider>('wt-divider', defineWtDivider, [
  'direction',
  'borderStyle',
  'variant',
  'color',
  'borderWidth'
]);


export const WtGridLayout: StencilVueComponent<JSX.WtGridLayout> = /*@__PURE__*/ defineContainer<JSX.WtGridLayout>('wt-grid-layout', defineWtGridLayout, [
  'items',
  'columns',
  'editable',
  'gap',
  'collisionTolerance',
  'storageKey',
  'wt-layout-change',
  'wt-layout-save',
  'wt-layout-error',
  'wt-layout-interaction'
], [
  'wt-layout-change',
  'wt-layout-save',
  'wt-layout-error',
  'wt-layout-interaction'
]);


export const WtHeatBar: StencilVueComponent<JSX.WtHeatBar> = /*@__PURE__*/ defineContainer<JSX.WtHeatBar>('wt-heat-bar', defineWtHeatBar, [
  'blinkClass',
  'position',
  'direction',
  'containerSelector',
  'heatItemData',
  'minCurrentHeight'
]);


export const WtIcon: StencilVueComponent<JSX.WtIcon> = /*@__PURE__*/ defineContainer<JSX.WtIcon>('wt-icon', defineWtIcon, [
  'name',
  'size',
  'color',
  'styles',
  'classNames',
  'rotate',
  'spin'
]);


export const WtInput: StencilVueComponent<JSX.WtInput, JSX.WtInput["modelValue"]> = /*@__PURE__*/ defineContainer<JSX.WtInput, JSX.WtInput["modelValue"]>('wt-input', defineWtInput, [
  'class',
  'error',
  'type',
  'placeholder',
  'disabled',
  'size',
  'defaultValue',
  'modelValue',
  'wt-focus',
  'wt-input',
  'updateModelValue'
], [
  'wt-focus',
  'wt-input',
  'updateModelValue'
],
'modelValue', 'updateModelValue', 'detail');


export const WtLink: StencilVueComponent<JSX.WtLink> = /*@__PURE__*/ defineContainer<JSX.WtLink>('wt-link', defineWtLink, [
  'href',
  'target',
  'rel',
  'size',
  'underline',
  'disabled',
  'color',
  'text'
]);


export const WtLoading: StencilVueComponent<JSX.WtLoading> = /*@__PURE__*/ defineContainer<JSX.WtLoading>('wt-loading', defineWtLoading, [
  'size',
  'showText',
  'text'
]);


export const WtLogo: StencilVueComponent<JSX.WtLogo> = /*@__PURE__*/ defineContainer<JSX.WtLogo>('wt-logo', defineWtLogo, [
  'size',
  'environment',
  'text'
]);


export const WtModal: StencilVueComponent<JSX.WtModal, JSX.WtModal["open"]> = /*@__PURE__*/ defineContainer<JSX.WtModal, JSX.WtModal["open"]>('wt-modal', defineWtModal, [
  'open',
  'titleText',
  'top',
  'showOverlay',
  'showCloseIcon',
  'beforeClose',
  'wt-open-change',
  'updateModelValue'
], [
  'wt-open-change',
  'updateModelValue'
],
'open', 'updateModelValue', 'detail');


export const WtNotification: StencilVueComponent<JSX.WtNotification> = /*@__PURE__*/ defineContainer<JSX.WtNotification>('wt-notification', defineWtNotification, [
  'type',
  'message',
  'titleText',
  'actionLabel',
  'isFullWidth',
  'showClose',
  'wt-close',
  'wt-action'
], [
  'wt-close',
  'wt-action'
]);


export const WtProgress: StencilVueComponent<JSX.WtProgress> = /*@__PURE__*/ defineContainer<JSX.WtProgress>('wt-progress', defineWtProgress, [
  'label',
  'type',
  'shape',
  'percentage'
]);


export const WtRadio: StencilVueComponent<JSX.WtRadio, JSX.WtRadio["modelValue"]> = /*@__PURE__*/ defineContainer<JSX.WtRadio, JSX.WtRadio["modelValue"]>('wt-radio', defineWtRadio, [
  'value',
  'modelValue',
  'disabled',
  'size',
  'name',
  'wt-change',
  'updateModelValue'
], [
  'wt-change',
  'updateModelValue'
],
'modelValue', 'updateModelValue', 'detail');


export const WtScrollbar: StencilVueComponent<JSX.WtScrollbar> = /*@__PURE__*/ defineContainer<JSX.WtScrollbar>('wt-scrollbar', defineWtScrollbar, [
  'size',
  'always',
  'wrapperClass',
  'wt-scroll'
], [
  'wt-scroll'
]);


export const WtSearch: StencilVueComponent<JSX.WtSearch> = /*@__PURE__*/ defineContainer<JSX.WtSearch>('wt-search', defineWtSearch, [
  'size',
  'placeholder',
  'disabled',
  'clearable',
  'modelValue',
  'defaultValue',
  'width',
  'wt-input',
  'wt-clear',
  'wt-search',
  'updateModelValue'
], [
  'wt-input',
  'wt-clear',
  'wt-search',
  'updateModelValue'
]);


export const WtSwitch: StencilVueComponent<JSX.WtSwitch, JSX.WtSwitch["modelValue"]> = /*@__PURE__*/ defineContainer<JSX.WtSwitch, JSX.WtSwitch["modelValue"]>('wt-switch', defineWtSwitch, [
  'modelValue',
  'disabled',
  'size',
  'updateModelValue',
  'wt-change'
], [
  'updateModelValue',
  'wt-change'
],
'modelValue', 'updateModelValue', 'detail');


export const WtTabBar: StencilVueComponent<JSX.WtTabBar> = /*@__PURE__*/ defineContainer<JSX.WtTabBar>('wt-tab-bar', defineWtTabBar, [
  'list',
  'activeValue',
  'wt-change'
], [
  'wt-change'
]);


export const WtTag: StencilVueComponent<JSX.WtTag> = /*@__PURE__*/ defineContainer<JSX.WtTag>('wt-tag', defineWtTag, [
  'type',
  'variant'
]);


export const WtTooltip: StencilVueComponent<JSX.WtTooltip> = /*@__PURE__*/ defineContainer<JSX.WtTooltip>('wt-tooltip', defineWtTooltip, [
  'content',
  'placement',
  'trigger',
  'open',
  'disabled',
  'showArrow',
  'autoAdjust',
  'maxWidth',
  'showAfter',
  'hideAfter',
  'wt-open-change',
  'updateModelValue'
], [
  'wt-open-change',
  'updateModelValue'
]);


export const WtTree: StencilVueComponent<JSX.WtTree> = /*@__PURE__*/ defineContainer<JSX.WtTree>('wt-tree', defineWtTree, [
  'tree',
  'filter',
  'lazy',
  'load',
  'showCheckbox',
  'treeDraggable',
  'nodeUpdate',
  'activeChange'
], [
  'nodeUpdate',
  'activeChange'
]);


