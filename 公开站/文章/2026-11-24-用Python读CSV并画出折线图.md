# 用 Python 读一份 CSV 并画出折线图

标签：python, pandas, 数据处理

20:05  这篇记录我怎么把一份 CSV 读进来、算几个统计量、再画一张图。起因是我手头有一份数据，想先看看长什么样，结果没想到这么简单的事折腾了快三个小时。

## 准备

20:20  我先装了 pandas 和 matplotlib，然后写：

```python
import pandas as pd
import matplotlib.pyplot as plt

# 中文字体，不然图上全是方块
plt.rcParams['font.sans-serif'] = ['Microsoft YaHei']
plt.rcParams['axes.unicode_minus'] = False
```

axes.unicode_minus = False 这行是给负号准备的。不加的话负号会显示成方块，看起来像乱码。我第一次跑的时候忘了加这行，图上负号果然变成方块，我还以为是数据有问题，检查了半天原始 CSV。

## 读文件

20:45  读文件的代码：

```python
df = pd.read_csv('数据.csv', parse_dates=['date'])
df = df.sort_values('date').set_index('date')
print(df.head())
print(df.shape)
```

parse_dates 很关键。不指定的话日期是字符串，后面按时间切片会报 TypeError: '<' not supported between 'str' and 'datetime'。我第一次没加 parse_dates，后面画图的时候直接报错，回头来改这里。df.head() 打出来一看，date 列确实是字符串，我才意识到问题在哪。

21:10  但是加完 parse_dates 之后我又踩了一个坑：我的 CSV 里日期列不叫 date，叫 Date，大小写不一样。我直接复制粘贴了网上的代码，没仔细看自己的表头，结果报 KeyError。改完列名重新跑，终于对了。这种低级错误让我有点烦，但确实是自己太急了。

## 算几个数

21:35  算统计量的代码：

```python
df['ret'] = df['close'].pct_change()      # 每日变化
df['cum'] = (1 + df['ret']).cumprod()     # 累计

print('总天数 :', len(df))
print('累计涨幅:', round(df['cum'].iloc[-1] - 1, 4))
print('年化波动:', round(df['ret'].std() * (252 ** 0.5), 4))
print('最大回落:', round((df['cum'] / df['cum'].cummax() - 1).min(), 4))
```

(1 + ret).cumprod() 比直接累加 ret 准确，因为每天复利。差一点点，但算长期结果的时候差得不少。我第一次直接用了 cumsum，算出来的数和预期差很远，还以为是数据源错了。后来查文档才知道应该用 cumprod。这是第二个返工的地方。

22:00  年化波动那行，std() 默认是样本标准差（ddof=1）。如果你要和别人的结果对数，先问清对方用的是哪种。我当时没注意这个，后来和朋友对数对不上，才发现他用了 ddof=0。这个坑今天先记在这里，以后再说。

## 画图

22:25  画图的代码：

```python
fig, ax = plt.subplots(figsize=(10, 4))
ax.plot(df.index, df['cum'], color='#3fb950', linewidth=1.4)
ax.set_title('累计走势')
ax.grid(alpha=0.2)
fig.tight_layout()
fig.savefig('走势.png', dpi=120)
```

跑完之后我打开 走势.png，发现线开头断了一截。查了一下才知道 pct_change() 第一行是 NaN，因为第一天没有前一天可以比。画图前要 dropna()，否则线开头会断一截。我加了一行 df = df.dropna() 重新跑，图才完整。这是第三个返工，已经晚上 10 点半了，我有点困，但又不甘心就这么睡。

22:50  还有一个坑：cumprod() 的起点是 1 不是 0，所以累计涨幅要用 cum - 1，不是直接取 cum。我第一次看结果觉得涨幅太小，怀疑公式错了，检查了一遍才发现是理解问题，不是代码问题。

## 小结

23:15  数据处理这件事，90% 的坑在格式和时间顺序上。代码本身不难，难的是知道数据对不对。cumprod 和 cumsum 那一步我返工了两次，dropna 又是一次，加上 parse_dates 的列名问题， tonight 总共返工了四次，比我想象的累多了。

下一篇想写：怎么把一堆 CSV 合并成一张表。但今天先到这，眼睛已经睁不开了。
